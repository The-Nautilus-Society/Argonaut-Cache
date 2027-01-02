#!/usr/bin/env python3
"""Publish only validated, static URL-class data from an exact Argonaut release."""
import argparse
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import urllib.error
import urllib.request
import zipfile
import zlib
from pathlib import Path

REPO = "The-Nautilus-Society/Argonaut"
STEM = "argonaut-hydrus-url-classes"
DEST = Path(__file__).resolve().parents[1] / "hydrus-url-classes"
MAX_PACK = 5_000_000
FIXED = {STEM+".json", STEM+".png", STEM+"-mirrors-only.json", "README.txt"}
INDIVIDUAL = re.compile(r"individual/[a-z0-9-]{1,140}\.json\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
TAG = re.compile(r"v?\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?\Z")

def get(url, limit):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"Argonaut-Cache-URL-Pack"}),timeout=30) as r:
        data = r.read(limit+1)
    if len(data)>limit:
        raise ValueError("Download exceeds size limit")
    return data

def validate_class(c):
    if not isinstance(c,list) or len(c)!=4 or c[0]!=50 or c[2]!=15 or not isinstance(c[1],str) or not isinstance(c[3],list):
        raise ValueError("Not a Hydrus v700 URL class")
    v=c[3]
    if len(v)!=17 or not SHA.fullmatch(v[0]) or v[9] or v[10][2][0] or v[12][2][0]:
        raise ValueError("Unexpected class identity, headers, or converter")
    return v[0]

def validate_list(data):
    o=json.loads(data)
    if not isinstance(o,list) or len(o)!=3 or o[:2]!=[26,3]:
        raise ValueError("Not a Hydrus serialisable list")
    found={}
    for item in o[2]:
        if not isinstance(item,list) or len(item)!=2 or item[0]!=2:
            raise ValueError("Unexpected list member")
        c=item[1]; key=validate_class(c)
        if key in found:
            raise ValueError("Duplicate class ID")
        found[key]=c
    if not found:
        raise ValueError("Empty pack")
    return found

def png_payload(data):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG")
    at=8; compressed=bytearray(); w=h=0
    while at+12<=len(data):
        n=struct.unpack_from(">I",data,at)[0]
        k=data[at+4:at+8]; v=data[at+8:at+8+n]
        if at+12+n>len(data) or zlib.crc32(k+v)&0xffffffff!=struct.unpack_from(">I",data,at+8+n)[0]:
            raise ValueError("Invalid PNG chunk")
        if k==b"IHDR":
            w,h,b,c,co,f,i=struct.unpack(">IIBBBBB",v)
            if not 2<=w<=2048 or not 2<=h<=4096 or (b,c,co,f,i)!=(8,0,0,0,0):
                raise ValueError("Unexpected PNG type")
        elif k==b"IDAT":
            compressed.extend(v)
        elif k==b"IEND":
            break
        at+=n+12
    if not w or not h:
        raise ValueError("Missing PNG dimensions")
    d=zlib.decompressobj(); pixels=d.decompress(compressed,(w+1)*h+1)
    if len(pixels)!=(w+1)*h or not d.eof:
        raise ValueError("Invalid PNG data length")
    if any(pixels[i]!=0 for i in range(0,len(pixels),w+1)):
        raise ValueError("Unexpected PNG filter")
    raw=b"".join(pixels[i+1:i+w+1] for i in range(0,len(pixels),w+1))
    top=struct.unpack_from(">H",raw)[0]
    if not 0<top<h:
        raise ValueError("Invalid Hydrus header")
    size=struct.unpack_from(">I",raw,top*w)[0]
    payload=raw[top*w+4:top*w+4+size]
    if len(payload)!=size:
        raise ValueError("Truncated Hydrus payload")
    d=zlib.decompressobj(); result=d.decompress(payload,MAX_PACK+1)
    if len(result)>MAX_PACK or not d.eof:
        raise ValueError("Invalid Hydrus payload length")
    return result

def inspect(pack):
    if len(pack)>MAX_PACK:
        raise ValueError("Pack too large")
    out={}
    with zipfile.ZipFile(io.BytesIO(pack)) as z:
        info=z.infolist()
        if len(info)>2000 or sum(i.file_size for i in info)>MAX_PACK:
            raise ValueError("Pack exceeds expansion limit")
        for i in info:
            n=i.filename
            if n in out or n not in FIXED and not INDIVIDUAL.fullmatch(n):
                raise ValueError("Unexpected or duplicate export path")
            if i.is_dir() or i.file_size>1_000_000 or ((i.external_attr>>16)&0o170000) not in (0,0o100000):
                raise ValueError("Unexpected member type")
            out[n]=z.read(i)
    if not FIXED.issubset(out):
        raise ValueError("Missing required import files")
    merged=validate_list(out[STEM+".json"])
    if png_payload(out[STEM+".png"])!=out[STEM+".json"]:
        raise ValueError("PNG and JSON disagree")
    mirrors=validate_list(out[STEM+"-mirrors-only.json"])
    if any(merged.get(k)!=v for k,v in mirrors.items()):
        raise ValueError("Mirror subset mismatch")
    individuals={}
    for n, data in out.items():
        if INDIVIDUAL.fullmatch(n):
            c=json.loads(data); k=validate_class(c)
            if k in individuals:
                raise ValueError("Duplicate individual class")
            individuals[k]=c
    if individuals!=merged:
        raise ValueError("Individual classes and merged pack disagree")
    out[STEM+".zip"]=pack
    return out

def stage(pack, dest):
    new=inspect(pack)
    if dest.is_symlink():
        raise ValueError("Unsafe destination")
    old_path=dest/(STEM+".zip")
    old=inspect(old_path.read_bytes()) if old_path.is_file() else {}
    # Protect loose edits; remove only obsolete files owned by the previous pack.
    for n, data in old.items():
        p=dest/n
        if p.is_symlink() or p.exists() and p.read_bytes()!=data and (n not in new or p.read_bytes()!=new[n]):
            raise ValueError("Existing generated file was modified independently: "+n)
    for n, data in new.items():
        p=dest/n
        if p.is_symlink() or p.parent.is_symlink() or p.exists() and n not in old and p.read_bytes()!=data:
            raise ValueError("Refusing to overwrite unowned file: "+n)
    for n, data in sorted(new.items()):
        p=dest/n
        if not p.exists() or p.read_bytes()!=data:
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(data)
    for n in old.keys()-new.keys():
        p=dest/n
        if p.is_file():
            p.unlink()

def released_sha():
    releases=json.loads(get(f"https://api.github.com/repos/{REPO}/releases?per_page=20",2_000_000))
    live=[r for r in releases if not r.get("draft") and r.get("published_at") and TAG.fullmatch(r.get("tag_name",""))]
    if not live:
        return None
    tag=max(live,key=lambda r:r["published_at"])["tag_name"]
    ref="refs/tags/"+tag
    result=subprocess.check_output(["git","ls-remote","https://github.com/"+REPO+".git",ref,ref+"^{}"],text=True)
    refs={r:h for h,r in (line.split() for line in result.splitlines())}
    sha=refs.get(ref+"^{}",refs.get(ref,""))
    if not SHA.fullmatch(sha):
        raise ValueError("Could not pin exact SHA-256 release tag")
    return sha

def fetch(sha):
    if not SHA.fullmatch(sha):
        raise ValueError("Not a SHA-256 commit")
    return get(f"https://raw.githubusercontent.com/{REPO}/{sha}/src-tauri/resources/{STEM}.zip",MAX_PACK)

def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="mode",required=True)
    f=sub.add_parser("local");f.add_argument("archive",type=Path)
    sub.add_parser("prepare")
    f=sub.add_parser("stage");f.add_argument("source");f.add_argument("checksum")
    args=p.parse_args()
    if args.mode=="local":
        stage(args.archive.read_bytes(),DEST)
    elif args.mode=="prepare":
        sha=released_sha()
        if not sha:
            print("No published Argonaut release")
            return
        try:
            pack=fetch(sha)
        except urllib.error.HTTPError as e:
            if e.code==404:
                print("Published release has no bundled URL classes yet.")
                return
            raise
        files=inspect(pack)
        if all((DEST/n).is_file() and not (DEST/n).is_symlink() and (DEST/n).read_bytes()==data for n,data in files.items()):
            print("Published URL classes unchanged.")
            return
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            out.write(f"needed=true\nsource={sha}\nchecksum={hashlib.sha256(pack).hexdigest()}\n")
    else:
        pack=fetch(args.source)
        if not SHA.fullmatch(args.checksum) or hashlib.sha256(pack).hexdigest()!=args.checksum:
            raise ValueError("Released pack changed since preflight")
        stage(pack,DEST)

if __name__=="__main__":
    main()
