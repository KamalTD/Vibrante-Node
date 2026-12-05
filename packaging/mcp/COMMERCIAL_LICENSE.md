# Vibrante-Node — Commercial License Agreement

**Version 1.0 · Effective 2026-05-11**  
Copyright © 2024–2026 Mahmoud Kamal (KamalTD). All rights reserved.

---

## 1. Definitions

| Term | Meaning |
|---|---|
| **"Software"** | The Vibrante-Node application, runtime, official plugin packs, node libraries, and enterprise integrations |
| **"Commercial Use"** | Any use that generates revenue, is part of a paid pipeline, supports a paying client, or runs within a commercial organisation's production infrastructure |
| **"Studio Deployment"** | Installation of the Software on more than one workstation, or on a shared server, within a commercial production environment |
| **"SaaS Deployment"** | Hosting the Software (or any derivative) as a networked service accessible to third parties |
| **"Open Production"** | A project whose final output is released publicly without charge and whose pipeline tooling is not sold or licensed |
| **"Individual"** | A single human operator using the Software on their own workstation for personal, educational, or non-commercial purposes |
| **"Houdini Integration Plugin"** | The official enterprise integration component in `plugins/houdini/`, comprising the JSON-RPC command server (`vibrante_hou_server.py`), the launch module (`vibrante_node_houdini.py`), the Houdini node library (`v_nodes_houdini/`), and the script collection (`v_scripts_houdini/`) |
| **"DCC Integration Plugin"** | Any official Vibrante-Node plugin that bridges the application to a Digital Content Creation tool (Houdini, Maya, Blender, etc.) via a local inter-process protocol |

---

## 2. Free Usage — No Commercial License Required

A commercial license is **not required** in the following situations:

- **Individuals** using the software on a personal workstation for personal projects, portfolio work, or skill development.
- **Students and educators** using the software for coursework, academic research, or classroom instruction.
- **Open productions** where the pipeline tooling is not itself a commercial product and the final work is distributed freely.
- **Open-source contributors** evaluating or extending the Software to submit patches upstream.
- **Internal prototyping** at a commercial studio for a period not exceeding 30 days.

---

## 3. Commercial License Required

A commercial license **is required** for:

### 3.1 Studio Pipeline Deployment

Use of the Software as part of a production pipeline at any commercial studio, production company, post-production house, or VFX facility, regardless of whether the Software is modified.

This includes:
- Multi-seat installation across a studio network
- Integration into a proprietary pipeline toolset distributed to artists
- Use on render farm nodes for pipeline automation tasks
- Centralised server deployments orchestrating DCC applications

### 3.2 SaaS and Cloud Deployment

Hosting the Software's runtime or any derivative work as a networked service that third parties access. The AGPLv3 network-use clause applies to open-source components; commercial plugin packs and enterprise integrations additionally require this commercial license.

### 3.3 Commercial Productions

Delivering client work, paid visual effects shots, motion graphics, or data-processing pipelines where Vibrante-Node automates part of the billable workflow.

### 3.4 Proprietary Plugins and Node Packs

Building and distributing closed-source nodes, plugin packs, or node libraries that extend Vibrante-Node without releasing source code under the AGPLv3.

### 3.5 Render Farm Integration

Automated integration of Vibrante-Node with commercial render management systems (Deadline, Tractor, Royal Render, etc.) within a commercial render farm operation.

### 3.6 Closed-Source Enterprise Integrations

Embedding or bundling Vibrante-Node (or a derivative) inside a proprietary commercial application, SaaS product, or enterprise platform.

### 3.7 DCC Integration Plugin Deployment

Use of any official DCC Integration Plugin — including the **Houdini Integration Plugin** (`plugins/houdini/`) — as part of any commercial pipeline, regardless of whether the host DCC application is itself licensed commercially.

This includes:

- Running `vibrante_hou_server.py` inside a studio-owned Houdini installation to bridge a commercial pipeline.
- Using the `v_nodes_houdini/` node library or `v_scripts_houdini/` scripts in a commercial production workflow.
- Distributing a pre-configured `vibrante_node.json` Houdini package to artists within a commercial studio environment.
- Integrating the Plugin with automated render farm or pipeline orchestration systems (Deadline, Tractor, Royal Render, etc.) for commercial work.
- Embedding the Plugin's TCP command server as part of a proprietary DCC pipeline tool distributed to clients or third parties.

> **Note:** The Houdini Integration Plugin is governed by the license notice in `plugins/houdini/LICENSE` in addition to this agreement. In the event of any conflict, this agreement takes precedence.

---

## 4. License Tiers

| Tier | Scope | Contact |
|---|---|---|
| **Studio Seat** | Single named artist at a commercial studio | contact@vibrante-node.com |
| **Studio Pipeline** | Unlimited seats within a single studio entity | contact@vibrante-node.com |
| **Enterprise** | Multi-studio, cloud deployment, SaaS, OEM embedding | contact@vibrante-node.com |

Pricing and terms are negotiated per engagement. Contact the author at **contact@vibrante-node.com** to request a quote.

---

## 5. Grant of License

Upon purchase of the applicable commercial license tier, the Licensor grants the Licensee a non-exclusive, non-transferable, non-sublicensable right to:

- Install and use the Software within the scope defined by the purchased tier.
- Integrate the Software into the Licensee's internal pipeline tools and workflows.
- Receive access to officially supported plugin packs and enterprise node libraries covered by the license.

The commercial license does **not** grant rights to:

- Redistribute the Software or its components to third parties.
- Sublicense, resell, or white-label the Software without a separate OEM agreement.
- Remove or obscure copyright notices, license headers, or attribution strings.

---

## 6. Support Terms

Commercial license holders receive:

- Priority bug reports via direct email to the author.
- Timely responses on critical pipeline-blocking issues.
- Access to pre-release builds for validation.

Support is provided on a best-effort basis. No SLA is implied unless negotiated separately in writing.

---

## 7. Intellectual Property

All rights, title, and interest in and to the Software, including all intellectual property rights, remain exclusively with the Licensor. This agreement does not transfer ownership of any intellectual property.

Custom nodes and workflows created by the Licensee using the SDK (licensed under MIT) remain the Licensee's property.

---

## 8. Restrictions

The Licensee must not:

1. Use the Software to develop a competing visual node-graph automation product without a separate written agreement.
2. Reverse-engineer, decompile, or disassemble any commercially licensed binary component.
3. Circumvent the AGPLv3 network-use disclosure obligation for modified open-source components.
4. Use the Vibrante-Node name or logo in a manner that infringes trademark law or falsely implies endorsement by the Licensor.

---

## 9. Warranty Disclaimer

THE SOFTWARE IS PROVIDED "AS IS." THE LICENSOR MAKES NO WARRANTIES, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, OR NON-INFRINGEMENT. THE LICENSOR SHALL NOT BE LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES ARISING OUT OF OR RELATED TO THE USE OF THE SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.

---

## 10. Governing Law

This agreement is governed by the laws of the jurisdiction in which the Licensor is domiciled, without regard to conflict-of-law principles.

---

## 11. Contact

**Mahmoud Kamal**  
Email: contact@vibrante-node.com  
Website: [vibrante-node.com](https://vibrante-node.com)  
GitHub: [github.com/KamalTD](https://github.com/KamalTD)

For commercial licensing inquiries, please include:
- Studio name and size
- Intended deployment scope (seats, servers, geography)
- Expected start date

---

*See also: [LICENSE](LICENSE) - [CLA.md](CLA.md) - [THIRD_PARTY_NOTICES](packaging/THIRD_PARTY_NOTICES.txt)*
