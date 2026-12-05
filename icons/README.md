# Icons

## Vendor image replacements (2.5.0)

Five images in this directory were supplied by, or derived from, third-party
products and had no documented redistribution permission. They were replaced in
2.5.0 with original neutral letter badges generated for this project. The
filenames and pixel dimensions were preserved so that every `icon_path`
reference in `nodes/*.json` and in the UI continues to resolve.

| File | Size | Original source (unverified) | Replacement |
|---|---|---|---|
| `blender_icon.png` | 524x524 | Blender Foundation logo | Neutral "B" badge |
| `houdini_icon.png` | 520x520 | SideFX Houdini logo | Neutral "H" badge |
| `maya_icon.jpg` | 142x150 | Autodesk Maya logo | Neutral "M" badge |
| `prism_icon.png` | 651x798 | Prism Pipeline product icon | Neutral "P" badge |
| `210429_DeadlineFreeOn10RenderMachines.jpg` | 133x128 | AWS Thinkbox Deadline promotional badge | Neutral "R" badge |

The badges are solid-colour rounded rectangles with a white letter and contain
no vendor artwork, wordmark, logo geometry or brand colour sampling. They are
**not** redrawn versions of the originals and are not offered as substitutes
for the vendors' marks. They exist only so that a node that targets a DCC
product has a stable, clearly generic placeholder.

No trademark rights are claimed. Product names remain the property of their
owners, and their appearance in node names or descriptions is nominative.

## Generic UI glyphs

The remaining icons are small generic UI glyphs (arrows, files, folders,
database, gear, check marks and similar). No third-party icon set could be
identified for them; they carry no vendor branding. See the P8 issue register
for the accepted-risk disposition.

## Provenance changes

Hashes of the replaced files are recorded in the P8 remediation report.
`icons/houdini.svg` is a project-original generic glyph (byte-identical to
`icons/code.svg`); it is not the SideFX logo.
