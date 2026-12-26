# Notes for maintainers

## Ribbon

The [layout](../plugins/sheet_metal_plus/unified.py) uses a leading @ for an existing host command. A pipe separates variants. For example, `@Flange|flange_span|pair|triple` keeps the native tool as the primary action. The original buttons are retained for dispatch and restored when the plug-in is disabled.

The adapter wraps the in-memory ribbon builder on the tested host. It uses private UI classes, so moving these hooks into a supported API would help maintain compatibility. A small first change could let a plug-in name a target panel and a placement hint. A second change could add variants to an existing button. Both should support command search, removal on disable and a predictable fallback for unknown targets.

## Data and compatibility

- [Feature providers](../plugins/sheet_metal_plus/catalog.py) can retire selected actions as equivalent native functionality becomes available. Keep readers for previously saved plug-in features.
- [IPT Bridge runtime](../plugins/ipt_bridge/runtime067.py) adapts sheet metal handling in memory. Its [tree integration](../plugins/ipt_bridge/iam_tree.py) is also host-specific. Some features remain fixed or approximate. Review the conversion report and recheck after editing parameters.
- [Package replay](../InventCraft%20Export/import05.py) uses a separate process. Local bend measurements, punch catalogs and production examples are deliberately absent. The included rule templates are rendered by prepare.py.
- Treat linked drawings and assemblies as a set. Verify dependencies, units and topology on disposable copies before using automatic updates.
- Verify thickness, radii, bend allowance, tool position, flat dimensions and material rules independently before releasing manufacturing data.

## Scope of the checks

The public tests cover bundle creation, a synthetic bend table, plug-in loading and ribbon lifecycle. During local development I also checked the five plug-ins together, arrow-menu routing, command repeat and five ribbon widths. Nine previously converted models rebuilt in the desktop application and its worker. Those models are private. This sample does not establish full Inventor feature parity or validate every production geometry.

Please keep proposed upstream changes small and include focused tests. The [InventCraft contribution guide](https://github.com/Artis-98/inventcraft/blob/main/CONTRIBUTING.md) describes the upstream review process.
