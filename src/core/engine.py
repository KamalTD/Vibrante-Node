import asyncio
from typing import Dict, Any, List, Set, Optional
from uuid import UUID
from src.core.events import EngineSink
from src.core.graph import GraphManager
from src.core.registry import NodeRegistry
from src.utils.qt_compat import QtCore, Signal
from src.utils.runtime import SafeRuntime
from src.nodes.base import BaseNode

QObject = QtCore.QObject


class _QtSignalSink:
    """Default event sink: forwards engine events to the public Qt signals.

    The QObject facade — node_started, node_finished, node_error, node_output,
    node_log, execution_finished — remains the production delivery channel.
    This adapter is how the engine's internal event boundary reaches that
    facade, so existing ``executor.node_*.connect(...)`` consumers (window.py,
    group_node.py, tests) are unaffected.
    """

    def __init__(self, executor: "NetworkExecutor") -> None:
        self._executor = executor

    def on_node_started(self, node_id: UUID) -> None:
        self._executor.node_started.emit(node_id)

    def on_node_finished(self, node_id: UUID, status: str) -> None:
        self._executor.node_finished.emit(node_id, status)

    def on_node_error(self, node_id: UUID, error_message: str) -> None:
        self._executor.node_error.emit(node_id, error_message)

    def on_node_output(self, node_id: UUID, output_data: Dict[str, Any]) -> None:
        self._executor.node_output.emit(node_id, output_data)

    def on_node_log(self, node_id: UUID, message: str, level: str) -> None:
        self._executor.node_log.emit(node_id, message, level)

    def on_execution_finished(self, success: bool) -> None:
        self._executor.execution_finished.emit(success)


class NetworkExecutor(QObject):
    # Signals for UI feedback
    node_started = Signal(UUID)
    node_finished = Signal(UUID, str) # node_id, status ('success' or 'failed')
    node_error = Signal(UUID, str)    # node_id, error_message
    node_output = Signal(UUID, dict)  # node_id, output_data
    node_log = Signal(UUID, str, str) # node_id, message, level
    execution_finished = Signal(bool) # success

    def __init__(self, graph_manager: GraphManager, sink: Optional[EngineSink] = None):
        super().__init__()
        self.graph_manager = graph_manager
        # Event boundary (R3): every engine emission is routed through a typed
        # sink. The default sink forwards to the public Qt signals (facade);
        # a recording/headless sink can be injected without consumers changing.
        self._sink: EngineSink = sink if sink is not None else _QtSignalSink(self)
        self.node_instances: Dict[UUID, Any] = {}
        self.node_results: Dict[UUID, Dict[str, Any]] = {}
        self._executed_nodes: Set[UUID] = set() # Nodes that finished successfully
        self._skipped_nodes: Set[UUID] = set()  # Nodes skipped as unknown node types (F-04b)
        self._currently_executing: Set[UUID] = set() # Nodes currently in the stack
        self._is_stopped = False
        self._active_tasks: Set[asyncio.Task] = set()
        self._finished_event: Optional[asyncio.Event] = None
        
        # Pre-calculated lookup maps
        self._incoming_data_conns: Dict[UUID, List[Any]] = {} 
        self._driven_by_flow: Set[UUID] = set()

    def stop(self) -> None:
        self._is_stopped = True
        for task in self._active_tasks:
            task.cancel()
        if self._finished_event is not None:
            self._finished_event.set()

    def _track_task(self, coro):
        """Helper to create and track a task in the current event loop."""
        if self._is_stopped: return None
        task = asyncio.create_task(coro)
        self._active_tasks.add(task)
        def on_done(t):
            self._active_tasks.discard(t)
            if not self._active_tasks:
                self._finished_event.set()
        task.add_done_callback(on_done)
        return task

    async def run(self, init_only: bool = False) -> None:
        """
        Executes the graph. Standardizes on flow-based execution via output triggers.

        :param init_only: When True, only run nodes with init_priority > 0 and
                          stop. Used after a workflow is loaded so init nodes
                          (login/auth/data-init) run automatically.
        """
        from src.nodes.base import BaseNode
        BaseNode.memory.clear()
        
        self._executed_nodes.clear()
        self._skipped_nodes.clear()
        self._currently_executing.clear()
        self._is_stopped = False
        self._active_tasks.clear()
        self._finished_event = asyncio.Event()
        
        # 1. PRE-CALCULATE LOOKUP MAPS
        self._incoming_data_conns = {}
        self._driven_by_flow = set()
        for conn in self.graph_manager.connections:
            if conn.is_exec:
                self._driven_by_flow.add(conn.to_node)
            else:
                self._incoming_data_conns.setdefault(conn.to_node, []).append(conn)

        # 2. PREPARE ALL NODES
        self.node_results = {}
        self.node_instances = {}
        
        for node_id, node_model in self.graph_manager.nodes.items():
            if self._is_stopped:
                self._sink.on_execution_finished(False)
                return
            
            node_class = NodeRegistry.get_class(node_model.node_id)
            if not node_class:
                # F-04b: an unknown node type must NOT abort the whole run.
                # Flag it per-node and continue so the remaining graph can
                # still execute (pipeline-style partial-failure semantics).
                err = f"Unknown node type: {node_model.node_id} (skipped)"
                self._skipped_nodes.add(node_id)
                self._sink.on_node_error(node_id, err)
                self._sink.on_node_log(node_id, err, "error")
                self.node_results[node_id] = {}
                continue
            
            instance = node_class()
            instance.name = node_model.node_id
            
            # 1. RESTORE DYNAMIC PORTS
            instance.restore_from_parameters(node_model.parameters)
            
            # 2. SYNC PARAMETERS
            # Ignore saved parameter values for ports that have incoming data connections,
            # so they start with their default state for each run.
            incoming_ports = {c.to_port for c in self._incoming_data_conns.get(node_id, [])}
            
            for p_name, p_val in node_model.parameters.items():
                # If this port will be driven by an incoming data connection, reset to its port default
                if p_name in incoming_ports:
                    port_obj = instance.inputs.get(p_name)
                    default = getattr(port_obj, 'default', None) if port_obj else None
                    instance.parameters[p_name] = default
                else:
                    # Copy saved workflow parameter into the instance even if the node
                    # didn't predefine that parameter (e.g. `python_code`). This ensures
                    # dynamic/runtime-only parameters saved in workflows are available
                    # during execution.
                    instance.parameters[p_name] = p_val
            
            instance.clear_outputs()
            self.node_instances[node_id] = instance
            self.node_results[node_id] = {}

            # SETUP HOOKS
            instance._check_stopped = lambda: self._is_stopped
            def create_logger(nid):
                return lambda msg, lvl: self._sink.on_node_log(nid, msg, lvl)
            instance._on_log = create_logger(node_id)
            instance._flush_pending_logs()

            def create_output_handler(nid):
                async def handler(name, value):
                    if self._is_stopped: return
                    
                    # Store result immediately
                    self.node_results[nid][name] = value
                    self._sink.on_node_output(nid, {name: value})
                    
                    # 1. REACTIVE DATA PROPAGATION
                    # exec_conns is defined below, but Python closures will find it
                    for conn in self.graph_manager.connections:
                        if conn.from_node == nid and conn.from_port == name and not conn.is_exec:
                            target_instance = self.node_instances.get(conn.to_node)
                            if target_instance:
                                # Sync both parameter and result cache
                                target_instance.parameters[conn.to_port] = value
                                self.node_results[conn.to_node][conn.to_port] = value

                                # Invalidate pure data nodes so they re-run next pull.
                                # This is essential for loops: when upstream data changes
                                # (e.g. current_index → get_list_item → entity → prism_get_shot_info)
                                # the data node must recompute, not serve a stale cached result.
                                if conn.to_node not in self._driven_by_flow:
                                    self._executed_nodes.discard(conn.to_node)

                                # Notify the target so reactive nodes (e.g. TwoWaySwitch, GetVariable)
                                # can update their own outputs when upstream data changes during execution.
                                # Only called here (reactive propagation), NOT in the pre-execute sync,
                                # to avoid calling on_parameter_changed with partially-synced parameters.
                                await target_instance.on_parameter_changed(conn.to_port, value)

                    # 2. FLOW-BASED ROUTING
                    if bool(value) is True: # Handle both True and truthy values for execution pins
                        node_inst = self.node_instances.get(nid)
                        port_def = node_inst.outputs.get(name) if node_inst else None
                        if port_def and getattr(port_def, 'data_type', 'any') == 'exec':
                            for conn in self.graph_manager.connections:
                                if conn.from_node == nid and conn.from_port == name and conn.is_exec:
                                    await self._execute_flow(conn.to_node)
                return handler
            instance._on_output = create_output_handler(node_id)

        # 2. PRISM BOOTSTRAP
        # If any prism_core_init node exists, initialise PrismCore before the
        # main execution loop so every prism_* node can resolve it from the
        # shared cache without requiring an explicit 'core' wire.
        await self._bootstrap_prism_if_needed()

        # 2.5 INIT NODES — run before the main graph (login, auth, data-init, etc.)
        await self._run_init_nodes()
        if self._is_stopped:
            self._sink.on_execution_finished(False)
            return

        # If init_only, stop here — caller wants the init phase only
        # (e.g. immediately after loading a saved workflow).
        if init_only:
            self._sink.on_execution_finished(True)
            return

        # 3. IDENTIFY ENTRY NODES
        exec_conns = [c for c in self.graph_manager.connections if c.is_exec]
        
        try:
            if exec_conns:
                # In flow mode, we start:
                # 1. Any node that has an exec_out but no connected exec_in
                # 2. Any pure data node (no exec pins at all) that has connections
                
                connected_nodes = {c.from_node for c in self.graph_manager.connections} | \
                                {c.to_node for c in self.graph_manager.connections}
                has_exec_in_conn = {c.to_node for c in exec_conns}
                
                entry_nodes = []
                for node_id, instance in self.node_instances.items():
                    if node_id not in connected_nodes: continue
                    if node_id in self._executed_nodes: continue  # already ran as init node

                    has_exec_in_pin = any(p.data_type == 'exec' for p in instance.inputs.values())
                    has_exec_out_pin = any(p.data_type == 'exec' for p in instance.outputs.values())

                    # Logic:
                    # 1. If it has no exec_in pin, it's a potential starter (data node or flow starter)
                    # 2. If it HAS an exec_in pin but NO connection to it, it's a flow starter
                    if not has_exec_in_pin:
                        entry_nodes.append(node_id)
                    elif node_id not in has_exec_in_conn:
                        entry_nodes.append(node_id)

                if entry_nodes:
                    for start_node in entry_nodes:
                        self._track_task(self._execute_flow(start_node))
                    
                    # WAIT FOR ALL FLOWS TO FINISH
                    while self._active_tasks and not self._is_stopped:
                        await self._finished_event.wait()
                        self._finished_event.clear()
                        await asyncio.sleep(0.05)
            else:
                # CLASSIC DATA-FLOW (Using Topological Sorting)
                # Execute the graph layer by layer as mandated by GEMINI.md
                layers = self.graph_manager.get_topological_sort()
                
                for layer in layers:
                    if self._is_stopped: break

                    # Skip nodes already executed by the init phase
                    layer = [nid for nid in layer if nid not in self._executed_nodes]
                    if not layer:
                        continue

                    # Track each node execution as a task so it can be cancelled
                    task_pairs = []
                    for nid in layer:
                        task = self._track_task(self._run_single_node(nid))
                        # Filter out None if _track_task returned None due to stop
                        if task is not None:
                            task_pairs.append((nid, task))

                    if task_pairs:
                        results = await asyncio.gather(*(t for _, t in task_pairs), return_exceptions=True)

                        # Check for errors or cancellation in layer. Node-level
                        # failures (exceptions caught by SafeRuntime) and escaped
                        # plumbing exceptions are now signalled per node inside
                        # _run_single_node_impl (R1/R1.1), so results here are
                        # normally booleans. This loop remains as a task-level
                        # backstop: if anything still reaches it as an Exception,
                        # report it per node instead of printing and silently
                        # dropping it. Cancellation means the user requested a
                        # stop — that is not a node failure and keeps the stop
                        # semantics intact.
                        for (nid, _task), res in zip(task_pairs, results):
                            if isinstance(res, asyncio.CancelledError):
                                self._is_stopped = True
                                break
                            if isinstance(res, Exception):
                                err = f"Node execution failed: {res}"
                                self._sink.on_node_error(nid, err)
                                self._sink.on_node_log(nid, err, "error")
                                self._sink.on_node_finished(nid, "failed")

        finally:
            self._sink.on_execution_finished(not self._is_stopped)

    async def _run_init_nodes(self):
        """Execute init-priority nodes (init_priority > 0) sequentially before the main graph.

        Higher init_priority values run first.  Each init node's full exec chain
        completes before the next init node starts.  Results are cached in
        _executed_nodes so the main loop skips them.
        """
        init_node_ids = sorted(
            [nid for nid, m in self.graph_manager.nodes.items() if getattr(m, 'init_priority', 0) > 0],
            key=lambda nid: self.graph_manager.nodes[nid].init_priority,
            reverse=True,
        )
        for node_id in init_node_ids:
            if self._is_stopped:
                return
            self._finished_event.clear()
            self._track_task(self._execute_flow(node_id))
            while self._active_tasks and not self._is_stopped:
                await self._finished_event.wait()
                self._finished_event.clear()
                await asyncio.sleep(0.05)

    async def _bootstrap_prism_if_needed(self):
        """Run bootstrap_prism_core before the main graph if a prism_core_init
        node is present and PrismCore is not already cached."""
        from src.utils.prism_core import resolve_prism_core, bootstrap_prism_core
        if resolve_prism_core() is not None:
            return
        for node_id, node_model in self.graph_manager.nodes.items():
            if node_model.node_id == "prism_core_init":
                params = node_model.parameters
                scripts_path = params.get("prism_scripts_path", "C:/Program Files/Prism2/Scripts")
                load_project = bool(params.get("load_project", True))
                show_ui = bool(params.get("show_ui", False))
                try:
                    bootstrap_prism_core(
                        prism_scripts_path=scripts_path,
                        load_project=load_project,
                        show_ui=show_ui,
                    )
                except Exception as e:
                    self._sink.on_node_log(node_id, f"Prism bootstrap failed: {e}", "error")
                break

    async def _execute_flow(self, node_id: UUID):
        """Executes a single node. Flow continuation is handled EXCLUSIVELY by set_output calls."""
        if self._is_stopped: return
        
        await self._run_single_node_impl(node_id, is_data_pull=False)

    async def _run_single_node(self, node_id: UUID) -> bool:
        # This method is now redundant for internal calls but kept for external/reactive entry points
        return await self._run_single_node_impl(node_id, is_data_pull=False)

    async def _run_single_node_impl(self, node_id: UUID, is_data_pull: bool = False) -> bool:
        """Internal implementation of node execution without locking, to allow recursion for data pulling."""
        if self._is_stopped: return False
        
        # Guard 1: Data Pulling Guard
        # If we are just pulling data dependencies, don't run the same node twice.
        # Flow triggers (is_data_pull=False) are allowed to re-run nodes (e.g. in loops).
        if is_data_pull and node_id in self._executed_nodes:
            return True
            
        # Guard 2: Re-entrancy Guard (Recursion Guard)
        # Prevents infinite stack depth if there's a cycle.
        if node_id in self._currently_executing:
            return True
            
        self._currently_executing.add(node_id)

        try:
            node_model = self.graph_manager.nodes.get(node_id)
            instance = self.node_instances.get(node_id)
            if instance is None:
                # F-04b: node was skipped during prepare (unknown type). Stop this
                # chain quietly — never raise a KeyError or abort the whole run.
                if node_id not in self._skipped_nodes:
                    self._skipped_nodes.add(node_id)
                    name = node_model.node_id if node_model else node_id
                    err = f"Unknown node type: {name} (skipped)"
                    self._sink.on_node_error(node_id, err)
                    self._sink.on_node_log(node_id, err, "error")
                    self.node_results[node_id] = {}
                return False

            # BYPASS: skip execution but pass exec flow through so the chain continues.
            if node_model and getattr(node_model, 'bypassed', False):
                self._sink.on_node_started(node_id)
                self._sink.on_node_finished(node_id, "success")
                # Fire every exec_out so downstream nodes still run.
                for conn in self.graph_manager.connections:
                    if conn.from_node == node_id and conn.is_exec:
                        await self._execute_flow(conn.to_node)
                return True

            # 1. PULL UPSTREAM DATA NODES (In Port Order)
            incoming = self._incoming_data_conns.get(node_id, [])

            for port_name in instance.inputs:
                for conn in incoming:
                    if conn.to_port == port_name:
                        from_id = conn.from_node
                        from_inst = self.node_instances.get(from_id)
                        if from_inst:
                            # Check if source node is pullable (either no exec_in, or it's not driven by flow)
                            is_driven_by_flow = from_id in self._driven_by_flow
                            if not is_driven_by_flow:
                                await self._run_single_node_impl(from_id, is_data_pull=True)

            self._sink.on_node_started(node_id)

            # Reset all exec outputs
            for name, port in instance.outputs.items():
                if port.data_type == 'exec':
                    instance.parameters[name] = None

            # Sync all inputs
            for conn in incoming:
                from_results = self.node_results.get(conn.from_node, {})
                if conn.from_port in from_results:
                    val = from_results.get(conn.from_port)
                    instance.parameters[conn.to_port] = val

            inputs = instance.parameters.copy()
            success, result, error = await SafeRuntime.run_node_safe(instance.execute, inputs)

            if success:
                self._executed_nodes.add(node_id)
                result = result or {}
                self.node_results[node_id].update(result)
                self._sink.on_node_output(node_id, result)
                self._sink.on_node_finished(node_id, "success")
                return True
            else:
                self._sink.on_node_error(node_id, error)
                self._sink.on_node_finished(node_id, "failed")
                return False
        except asyncio.CancelledError:
            # R1.1: user-driven stop / cancellation is not a node failure — let
            # the stop machinery report it (execution_finished(False)).
            raise
        except Exception as e:
            # R1.1: an exception escaped the per-node safe wrapper (engine
            # plumbing outside SafeRuntime — e.g. prepare, data-pull recursion,
            # bypass chain, flow routing, or post-execute bookkeeping). In flow
            # mode such an exception used to bubble out of the entry/init task
            # and was dropped silently by asyncio ("Task exception was never
            # retrieved") with no signals at all — or, when nested inside another
            # node's execute, it was caught by the ANCESTOR's SafeRuntime and
            # mis-attributed to the wrong node. Report it here for the node on
            # the stack — correct attribution, exactly once — and let the run
            # continue (F-04b pipeline semantics), the same way SafeRuntime
            # handles node-execute failures. Duplicates cannot occur: SafeRuntime
            # failures are returned (False, error), never raised, so they never
            # reach this clause.
            err = f"Node execution failed: {e}"
            self._sink.on_node_error(node_id, err)
            self._sink.on_node_log(node_id, err, "error")
            self._sink.on_node_finished(node_id, "failed")
            return False
        finally:
            self._currently_executing.discard(node_id)
