"""Check embedded punch input signatures against installed IDE definitions."""
import json
from pathlib import Path
from ipt_read import cast, digest


def signature(inputs):
    return sorted(i.Name.rsplit(':',1)[-1].strip().casefold() for i in inputs)


def inspect_tools(app,owned,source,catalog,rows):
    from ipt_com import _typed
    doc=_typed(app.Documents.Open(str(source),False))
    owned.append(doc)
    cd=cast(doc.ComponentDefinition,'SheetMetalComponentDefinition')
    tools=cast(cd.Features,'SheetMetalFeatures').PunchToolFeatures
    inspect_definitions(tools,catalog,rows)
    doc.Close(True)
    owned.pop()


def inspect_definitions(tools,catalog,rows):
    for row in rows:
        if not row.get('ide') or len(row.get('catalog',[]))!=1:
            continue
        file=(catalog/row['catalog'][0]).resolve()
        if catalog.resolve() not in file.parents or file.suffix.lower()!='.ide':
            raise ValueError('Invalid catalog location')
        try:
            before=digest(file)
            definition=tools.CreateiFeatureDefinition(str(file))
            names=signature(definition.iFeatureInputs)
            expected=sorted(x.rsplit(':',1)[-1].strip().casefold() for x in row['inputs'])
            row['template']=dict(sha256=before,input_names=names,
                                 compatible_names=names==expected,punch=bool(definition.IsPunchTool))
        except Exception as exc:
            row['template_issue']=str(exc)


if __name__=='__main__':
    import sys
    sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
    from ipt_com import session,shutdown
    root,catalog=map(lambda s:Path(s).resolve(),sys.argv[2:4])
    try:
        with session() as (app,owned):
            for file in sorted(root.glob('native/*/history.json')):
                model=json.loads(file.read_text(encoding='utf8'))
                rows=[f for f in model['features'] if f.get('ide')]
                if not rows:
                    continue
                source=root/'sources'/model['source']
                if digest(source)!=model['sha256']:
                    raise ValueError('Source mismatch')
                inspect_tools(app,owned,source,catalog,rows)
                (file.parent/'punches.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
                print(source.name, len(rows),flush=True)
    finally:
        shutdown()
