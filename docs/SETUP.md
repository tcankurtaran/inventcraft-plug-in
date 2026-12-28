# Windows setup

The development baseline is InventCraft 0.6.7 on Windows with 64-bit Python 3.11. The IPT runtime checks that exact host version. Sheet Metal Plus uses a version-specific ribbon adapter and falls back to separate plug-in tabs on other builds. Check compatibility before upgrading. Some paths in the readers refer to the standard Inventor 2017 and AutoCAD 2017 installation directories. Other installations may need path changes.

## Sheet Metal Plus only

1. Review the source. In InventCraft use Plugins → Manage Plugins → Open Plugins Folder.
2. Copy the entire `plugins/sheet_metal_plus` directory there. Keep the directory name. Back up an older copy outside the plug-ins folder before replacing it.
3. Reload and approve only code you have reviewed. Open a sheet metal part or use Convert to Sheet Metal. Look for **Sheet Metal → Create → Flange**.
4. Keep the plug-in enabled when reopening parts that use its custom features. Punch catalog data and material tables come from the local installation. A private punch catalog is not bundled.

## Reader bundle

The other tools use a local Python environment. The direct IPT/IAM workflow needs an installed, licensed Inventor with COM access. DWG extraction and clipboard paste use AutoCAD and its console. Do not install packages into InventCraft's own runtime.

From the repository root in PowerShell, use a dedicated virtual environment.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows.txt
.\.venv\Scripts\python.exe -B prepare.py --out bundle
```

This builds four plug-ins under `bundle/plugins`. Copy the individual plug-in directories you want to the folder opened by Manage Plugins. Keep the virtual environment at its original location. The builder writes machine-local reader paths and refuses to overwrite an existing output directory.

## Include ICExport

For all five plug-ins, use this alternative build command. Supply a trusted InventCraft 0.6.7 source checkout containing `inventcraft/__init__.py`. Use the dependencies required by that checkout as well.

```powershell
.\.venv\Scripts\python.exe -B prepare.py --source "C:\CAD\inventcraft" --out bundle-full
```

- Review the generated folders before use. The helper creates an isolated conversion profile that trusts just its own copy of IPT Bridge. It leaves your desktop trust preferences untouched.
- Enable IPT Bridge and ICExport in InventCraft. Keep the checkout, bundle and environment in place. Rebuild to a new directory if you move them.
- In Inventor, add the generated `bundle-full/InventCraft Export/InventCraft Export.iLogicVb` as an external rule. The repository version contains placeholders. Run the generated rule on a saved test part and select the output directory.
- Open the resulting `.icexport` package with **Plugins → Import ICExport**. Review the report for fixed steps, constraints and flat pattern checks. Exported packages can include source metadata, engineering data and punch resources. Keep them private.
- For DWG linking, work on a separate copy first. Inspect the selected project and dependencies before enabling Auto Update. For clipboard paste, check the unit setting and measure a known length in the resulting sketch.

## Tests

```powershell
py -3.11 -B tests/check.py
py -3.11 -B tests/bend.py
.\.venv\Scripts\python.exe -B tests/ribbon.py --source "C:\CAD\inventcraft"
```

The first two tests run without CAD. The third loads the five plug-ins and the trusted InventCraft source in a disposable Qt profile on Windows. It tests registration, ribbon layout, reload and the Contour Flange dialog on synthetic parts, including all nine combinations of thickness and width directions. It does not launch AutoCAD or Inventor. Only run it after reviewing the code.
