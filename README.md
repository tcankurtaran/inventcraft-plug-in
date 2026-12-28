# InventCraft Plug-in

I’ve used Autodesk Inventor for more than 20 years. Much of my work involves designing and manufacturing sheet metal products. When I started using [InventCraft](https://github.com/Artis-98/inventcraft), I built and installed plug-ins for the commands I needed in my daily work.

I’m sharing the source under the [MIT license](LICENSE). The InventCraft maintainer and other developers are welcome to adapt individual tools, integrate them into InventCraft, and publish updates. This is an independent project.

![A single Sheet Metal tab with the Create, Modify, Work Features, Pattern, Setup and Flat Pattern panels](docs/Sheet-Metal.png)

## What is here

| Plug-in | What I use it for | Source |
| --- | --- | --- |
| Sheet Metal Plus | Create flanges, folds, bends and seams, work with punches and export flat patterns. The ribbon puts related operations under one button. | [Commands](plugins/sheet_metal_plus/catalog.py) · [Ribbon](plugins/sheet_metal_plus/unified.py) |
| IPT Bridge | Read Inventor parts and assemblies, reconstruct supported operations and inspect assembly placement. | [Plug-in](plugins/ipt_bridge) · [Assembly tree](plugins/ipt_bridge/iam_tree.py) |
| ICExport | Capture a package from Inventor with an external iLogic rule and open it in InventCraft. | [Importer](plugins/icexport) · [Capture and replay](InventCraft%20Export) |
| DWG Bridge | Link drawing geometry to a sketch and update dependent models. | [Source](plugins/dwg_bridge) |
| Clipboard Bridge | Copy a selection in AutoCAD and paste it to scale into an active sketch. | [Source](plugins/clipboard_bridge) |

### A small example

**A red outline marks a command provided by these plug-ins.** Native InventCraft icons keep their original appearance. On a shared button, the icon shows which tool runs when you click the main area. Each entry under its arrow has its own indicator.

Click **Flange** to start the native command. Open the arrow for the red-framed width and corner options. Choosing a variant leaves the main action unchanged. **Sheet Metal Defaults** and **Punch Tool** use plug-in actions by default, with the native alternatives available in their menus.

| Flange | Cut | Sheet Metal Defaults |
| --- | --- | --- |
| ![Flange menu](docs/Flange.png) | ![Cut menu](docs/Cut.png) | ![Defaults menu](docs/Defaults.png) |

## Try it

See [Windows setup and tests](docs/SETUP.md). The repository contains editable Python, original SVG icons and external iLogic rule templates. Several dialogs and validation messages are in Turkish. CAD models, private tool libraries and Autodesk files are excluded.

## For the InventCraft maintainer

The smallest place to start is the [ribbon layout](plugins/sheet_metal_plus/unified.py). It combines 33 plug-in actions and 13 existing actions across four panels. The adapter currently relies on private Qt UI details. Stable panel and command IDs and a supported way to add menu variants would let us retire this adapter. [Integration notes and test scope](docs/INTEGRATION.md) explain the trade-offs.

You can fork this repository, incorporate individual modules with their license notices, or propose changes through pull requests. Please use synthetic geometry in public bug reports and omit production data.

## License

[MIT](LICENSE). Portions of IPT Bridge adapt InventCraft code by SIA IITEG. Keep the [original MIT notice](plugins/ipt_bridge/LICENSE-InventCraft.txt) with those portions. Autodesk products and InventCraft are separate projects with their respective owners.
