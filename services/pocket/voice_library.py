# Copyright (c) 2026 Michael Trejo
# SPDX-License-Identifier: MIT
"""Local voice catalog; stable IDs, atomic writes, bounded safetensors validation."""
import json, struct, uuid, os, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent / 'voices'
BUILTINS = ('alba','anna','azelma','jane','mary','vera','cosette')
MAX_BYTES = 64 * 1024 * 1024

def catalog():
    out = [{'id':v,'name':v.capitalize(),'custom':False} for v in BUILTINS]
    for p in sorted(ROOT.glob('*.safetensors')):
        if not re.fullmatch(r'custom(?:_[a-f0-9]{32})?', p.stem): continue
        try: name = json.loads(p.with_suffix('.json').read_text())['name']
        except (OSError, ValueError, KeyError): name = 'Custom voice' if p.stem=='custom' else p.stem
        out.append({'id':p.stem,'name':name,'custom':True})
    return out

def voice_source(v):
    if isinstance(v,str) and v in BUILTINS: return v
    if isinstance(v,str) and re.fullmatch(r'custom(?:_[a-f0-9]{32})?',v):
        p=ROOT/(v+'.safetensors')
        if p.is_file(): return str(p)
    raise ValueError('Unknown voice')

def validate(data):
    if len(data)<10 or len(data)>MAX_BYTES: raise ValueError('Voice must be a safetensors file under 64 MiB')
    n=struct.unpack('<Q',data[:8])[0]
    if n>1024*1024 or n>len(data)-8: raise ValueError('Invalid safetensors header')
    try: h=json.loads(data[8:8+n])
    except (ValueError,UnicodeError): raise ValueError('Invalid safetensors header')
    if not isinstance(h,dict): raise ValueError('Invalid tensor map')
    # Fixed schema from the bundled English (2026-10) export. The original
    # custom voice can now be deleted without disabling future imports.
    ref = {f'transformer.layers.{i}.self_attn/{key}': {'dtype': dtype, 'shape': shape}
           for i in range(6) for key, dtype, shape in (
               ('offset', 'I64', [1]), ('pad', 'I64', [1]),
               ('cache', 'F32', [2, 1, 1, 16, 64]))}
    keys=set(h)-{'__metadata__'}
    if keys!=set(ref)-{'__metadata__'}: raise ValueError('Not a compatible Pocket voice-state schema')
    sizes={'I64':8,'F32':4,'F16':2,'BF16':2,'I32':4,'F64':8,'U8':1,'BOOL':1}
    ranges=[]
    for k in keys:
        t=h[k]; r=ref[k]
        if not isinstance(t,dict) or t.get('dtype')!=r['dtype'] or not isinstance(t.get('shape'),list) or len(t['shape'])!=len(r['shape']): raise ValueError('Incompatible tensor: '+k)
        shape=t['shape']; off=t.get('data_offsets'); count=1
        if k.endswith('/cache') and (len(shape)!=5 or shape[:2]!=r['shape'][:2] or shape[3:]!=r['shape'][3:] or shape[2]<1):
            raise ValueError('Voice must use ELE Voice English (2026-10) attention-cache dimensions')
        if not k.endswith('/cache') and shape!=r['shape']:
            raise ValueError('Incompatible ELE Voice tensor shape: '+k)
        for dim in shape:
            if type(dim)!=int or dim<0: raise ValueError('Invalid tensor shape')
            count*=dim
        if not isinstance(off,list) or len(off)!=2 or any(type(x)!=int for x in off) or off[0]<0 or off[1]-off[0]!=count*sizes.get(t['dtype'],0): raise ValueError('Invalid tensor offsets')
        ranges.append(off)
    end=0
    for a,b in sorted(ranges):
        if a!=end: raise ValueError('Invalid tensor layout')
        end=b
    if end!=len(data)-8-n: raise ValueError('Invalid tensor data length')

def rename(v,name):
    name=name.strip() if isinstance(name,str) else ''
    if not name or len(name)>80: raise ValueError('Voice name must be 1–80 characters')
    p=Path(voice_source(v))
    if v in BUILTINS: raise ValueError('Built-in voices cannot be renamed')
    target=p.with_suffix('.json'); temp=target.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    temp.write_text(json.dumps({'name':name})); os.replace(temp,target)

def add(data,name):
    validate(data)
    if not isinstance(name,str): raise ValueError('Invalid voice name')
    name=name.strip() or 'Custom voice'
    if re.fullmatch(r'[a-fA-F0-9]{16,}',name): name='Custom voice'
    existing={v['name'].casefold() for v in catalog()}
    base=name[:80]; name=base; i=2
    while name.casefold() in existing:
        suffix=f' ({i})'; name=base[:80-len(suffix)]+suffix; i+=1
    ROOT.mkdir(parents=True,exist_ok=True); v='custom_'+uuid.uuid4().hex
    p=ROOT/(v+'.safetensors'); tmp=p.with_suffix('.tmp'); tmp.write_bytes(data); os.replace(tmp,p)
    rename(v,name); return v


def delete(v):
    if v in BUILTINS: raise ValueError('Built-in voices cannot be deleted')
    p = Path(voice_source(v))
    p.unlink()
    p.with_suffix('.json').unlink(missing_ok=True)
