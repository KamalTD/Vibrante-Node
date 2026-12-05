"""Build hook for the ``vibrante-node-runtime`` distribution.

The runtime distribution owns only the Qt-free part of ``src.utils``.  The
remaining utility modules (Qt compatibility, colour management, Prism, path
helpers, ...) are owned by the GUI distribution.  Filtering at the
``build_py`` level keeps one source of truth in the repository while ensuring
that every file in the published wheel has exactly one owning distribution.
"""

from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

# Modules in src/utils owned by vibrante-node-runtime.
_RUNTIME_UTILS = {"__init__", "hou_bridge", "vibrante_config"}


class build_py(_build_py):
    """Exclude GUI-owned src.utils modules from the runtime wheel."""

    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        if package == "src.utils":
            modules = [m for m in modules if m[1] in _RUNTIME_UTILS]
        return modules


setup(cmdclass={"build_py": build_py})
