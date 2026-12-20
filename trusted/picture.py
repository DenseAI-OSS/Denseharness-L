"""Read the developer's rendering in the same restricted filesystem as lab."""
from lab import *
import shlex
def preview(log,path):
    if type(path)!=str or len(path)>512 or not path.endswith(('.png','.jpg','.jpeg')):raise ValueError()
    code="""import base64,io,sys,pathlib
from PIL import Image
p=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert p.is_relative_to('/work') and p.is_file() and p.stat().st_size<12000000
with Image.open(p,formats=('PNG','JPEG')) as im:
    assert im.width*im.height<=16000000
    im.thumbnail((1500,1200))
    f=io.BytesIO()
    im.convert('RGB').save(f,'JPEG',quality=91)
    print(base64.b64encode(f.getvalue()).decode())
"""
    response=run(log,'/venv/bin/python -I -B -c '+shlex.quote(code)+' '+shlex.quote(path),picture=True)
    data=response['output'].strip()
    if response['exit'] or response['truncated'] or not base64.b64decode(data,validate=True).startswith(b'\xff\xd8\xff'):raise ValueError()
    return [{'type':'image','data':data,'mimeType':'image/jpeg'}]
