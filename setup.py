"""
Custom setuptools build hook for Vibrante-Node.

When building a wheel, this hook copies all read-only data assets
(nodes/, icons/, docs/, etc.) from the project root into the
vibrante_node/ package directory inside the build tree.

The pip-installed entry point (vibrante_node/app.py) detects the presence
of nodes/ inside its own package directory and patches resource_path()
accordingly.  Nothing is written to the source tree — all copies go to
the temporary build_lib/ directory that setuptools hands to bdist_wheel.

Development / editable installs are unaffected: the data lives at the
project root, and resource_path() resolves there naturally.
"""
import os
import shutil
from setuptools import setup
from setuptools.command.build_py import build_py as _build_py

# Directories at the project root that must be bundled inside vibrante_node/
_DATA_DIRS = [
    'nodes',
    'icons',
    'docs',
    'workflows',
    'vfx_workflows',
    'examples',
    'node_examples',
    'website_examples',
    'plugins',
    'LICENSES',
]

# Individual files at the project root to bundle
_DATA_FILES = [
    'splash.png',
    'logo.png',
    'LICENSE',
    'COMMERCIAL_LICENSE.md',
    'CLA.md',
    'packaging/THIRD_PARTY_NOTICES.txt',
]


# Never ship bytecode or local credential overrides (vibrante_node.local.json
# holds real tokens and is gitignored, but copytree reads the disk, not git).
_IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', '*.local.json')


class build_py(_build_py):
    """Extended build_py that bundles runtime data into the wheel."""

    # Package markers owned by the vibrante-node-runtime distribution.  The
    # GUI wheel must not install them: both wheels share the same top-level
    # ``src`` package directory, and duplicate ownership would let uninstalling
    # one distribution delete files owned by the other.
    _RUNTIME_OWNED = {
        ('src', '__init__'),
        ('src.utils', '__init__'),
        ('src.utils', 'hou_bridge'),
        ('src.utils', 'vibrante_config'),
    }

    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        return [m for m in modules if (m[0], m[1]) not in self._RUNTIME_OWNED]

    def run(self):
        super().run()
        pkg_dest = os.path.join(self.build_lib, 'vibrante_node')
        os.makedirs(pkg_dest, exist_ok=True)

        for dir_name in _DATA_DIRS:
            src = dir_name
            dst = os.path.join(pkg_dest, dir_name)
            if os.path.isdir(src):
                if os.path.exists(dst):
                    shutil.rmtree(dst)
                shutil.copytree(src, dst, ignore=_IGNORE)
                print(f'vibrante-node build: bundled {dir_name}/ -> vibrante_node/{dir_name}/')

        for file_name in _DATA_FILES:
            if os.path.isfile(file_name):
                shutil.copy2(file_name, pkg_dest)
                print(f'vibrante-node build: bundled {file_name} -> vibrante_node/{file_name}')


setup(cmdclass={'build_py': build_py})
