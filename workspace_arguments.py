"""Normalize export arguments before the private worker validates the path."""
def normalize(args):
    result=dict(args)
    if result.get('action')!='export':return result
    path=result.get('path')
    alias=result.get('file')
    if path and alias and path!=alias:
        raise ValueError('Export ambigu : utilise uniquement path pour le fichier à joindre.')
    path=path or alias
    if not isinstance(path,str) or not path.strip():
        raise ValueError('Export : path est obligatoire, par exemple /workspace/application-windows-x86_64.zip.')
    result['path']=path
    result.pop('file',None)
    return result
