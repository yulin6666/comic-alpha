"""Create lightweight web delivery copies. Preserve generated PNG masters intact."""
from pathlib import Path
from PIL import Image,ImageOps

ROOT=Path(__file__).resolve().parents[1]

def prepare():
    import sys
    sys.path.insert(0,str(ROOT/'player/backend'))
    from story_details import STORIES
    total=0
    for details in STORIES.values():
        output=ROOT/'player'/details['cover'].lstrip('/')
        source=output.with_suffix('.png')
        if not source.is_file():raise FileNotFoundError(source)
        with Image.open(source) as image:
            image=ImageOps.exif_transpose(image).convert('RGB')
            image.thumbnail((640,854),Image.Resampling.LANCZOS)
            image.save(output,'WEBP',quality=88,method=6)
        total+=output.stat().st_size
    print(f'Prepared {len(STORIES)} cover delivery files: {total/1024:.0f} KB total. PNG masters unchanged.')

if __name__=='__main__':prepare()
