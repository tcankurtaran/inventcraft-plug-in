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

Click **Flange** to start the native command. Open the arrow for the red-framed width and corner options. Choosing a variant leaves the main action unchanged. **Contour Flange**, **Sheet Metal Defaults** and **Punch Tool** use plug-in actions by default, with the native alternatives available in their menus.

| Flange | Cut | Sheet Metal Defaults |
| --- | --- | --- |
| ![Flange menu](docs/Flange.png) | ![Cut menu](docs/Cut.png) | ![Defaults menu](docs/Defaults.png) |

## Contour Flange

Finish an open line or tangent-arc sketch in a sheet metal part. Choose **Sheet Metal → Create → Contour Flange**. The arrow beside the button also opens the original InventCraft tool.

![Contour Flange with a flipped thickness and a 25 mm width](docs/Contour-Flange.png)

- **Profile** lists eligible sketches. Use **New Solid** to start a body. To add material to an existing body, choose **Join** and select the solid.
- **Offset Direction** places the sheet on one side of the profile, the opposite side (initial selection), or equally on both sides. The three buttons below **Distance** control the width along the sketch normal independently.
- For a flange on an existing sheet, select individual straight edges or pick a planar face with **Loop**. Click the count to clear. Align the sketch plane perpendicular to the starting edge. The aligned bend extension needs one full edge with straight sides. Use the perpendicular extension for partial widths, loops and free profiles.
- **Unfold Options** supplies a part-wide rule for plug-in flat DXF and Unfold. On InventCraft 0.6.7 a single contour body also uses the selected rule for Create Flat Pattern and drawing flat views. An existing corner rule takes precedence. **Bend** controls partial-edge relief and profile orientation. **Corner** controls automatic mitering and gap for adjacent full edges.
- The blue preview is temporary during creation. **Apply** commits the feature and keeps it open for adjustments using the same references. **OK** commits and closes. **Cancel** discards unapplied changes. Use **Edit Feature** to revisit the plug-in feature later.

### Checking a flat drawing

Save the model and update the drawing views after changing the sketch or bend rule. If the part is open, a flat view now reads the same document as the folded view. The adapter links unanchored overall dimensions between exact corners of the previous flat outline to its new extents. It leaves partial dimensions, existing links and cropped views alone. If no previous projection is available, check any loose dimensions and dimension the new edges.

The adapter runs in memory on 0.6.7. It leaves IPT Bridge models and parts without an explicit rule on their existing provider. Keep the plug-in enabled to reproduce table-based flat views. A document opened elsewhere can fall back to the host K factor.

## Try it

See [Windows setup and tests](docs/SETUP.md). The repository contains editable Python, original SVG icons and external iLogic rule templates. Several dialogs and validation messages are in Turkish. CAD models, private tool libraries and Autodesk files are excluded.

## For the InventCraft maintainer

The smallest place to start is the [ribbon layout](plugins/sheet_metal_plus/unified.py). It combines 33 plug-in actions and 13 existing actions across four panels. The adapter currently relies on private Qt UI details. Stable panel and command IDs and a supported way to add menu variants would let us retire this adapter. [Integration notes and test scope](docs/INTEGRATION.md) explain the trade-offs.

You can fork this repository, incorporate individual modules with their license notices, or propose changes through pull requests. Please use synthetic geometry in public bug reports and omit production data.

## License

[MIT](LICENSE). Portions of IPT Bridge adapt InventCraft code by SIA IITEG. Keep the [original MIT notice](plugins/ipt_bridge/LICENSE-InventCraft.txt) with those portions. Autodesk products and InventCraft are separate projects with their respective owners.
