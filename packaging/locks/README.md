# Release dependency locks

Each `*.lock` file is the pinned build input for one release channel.  The
format is deliberately plain `name==version` so that it can be used with
`pip install -r` and diffed in review.

| Lock | Channel | Status for 2.5.1 |
|---|---|---|
| `pypi-runtime.lock` | PyPI `vibrante-node-runtime` | released |
| `pypi-gui.lock` | PyPI `vibrante-node` (GUI wheel) | released |
| `pypi-mcp.lock` | PyPI `vibrante-mcp` | released |
| `pyinstaller-windows.lock` | Windows PyInstaller bundle | **not released** |

The AppImage lock is `linux/appimage/requirements-appimage.txt`, which is read
directly by `linux/appimage/build_appimage.sh`; it contains exact pins only.

## Regenerating

```sh
python tools/gen_locks.py            # rewrite every lock from the local env
python tools/check_build_inputs.py   # verify locks, metadata and licence files
```

## Limitations

* No hashes are recorded.  Producing `--hash` pins requires
  `pip download --hash`, which needs network access that the 2.5.0 build
  environment did not have.  `check_build_inputs.py` therefore verifies
  *versions*, not artifact digests.
* `google-generativeai` is not installed in the build environment.  Its entry
  in `pyinstaller-windows.lock` is marked `UNVERIFIED`, which is one of the
  reasons the Windows channel is not released.
