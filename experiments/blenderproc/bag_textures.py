from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np
import sys

folder=Path(sys.argv[1])
folder.mkdir(parents=True,exist_ok=True)
for face in ['front','end','top','back','bottom']:
    width=1024 if face!='end' else 416
    height=416 if face in ['top','bottom'] else 332
    image=Image.new('RGB',(width,height),(187,189,198))
    draw=ImageDraw.Draw(image)
    black=(25,24,29)
    if face=='front':
        path=[(column,round(245-135*abs((column-512)/512)**8)) for column in range(1024)]
        draw.line(path,fill=black,width=41)
        font=ImageFont.truetype('DejaVuSans.ttf',82)
        draw.text((512,152),'L I P O   S A F E',anchor='mm',fill=(187,189,198),stroke_width=2,stroke_fill=(35,35,41),font=font)
        draw.line([(0,297),(1024,297)],fill=(120,122,130),width=5)
    if face=='top':
        draw.rectangle((306,115,718,245),fill=(253,222,39))
        draw.text((512,141),'WARNING',anchor='mm',font=ImageFont.truetype('DejaVuSans-Bold.ttf',26),fill=(110,77,22))
        for row in range(167,226,14):
            for start in range(322,683,46):
                draw.line((start,row,start+39,row),width=4,fill=(159,126,32))
    if face=='end':
        draw.rectangle((0,0,width-1,height-1),outline=black,width=32)
        draw.polygon([(32,38),(208,159),(384,38),(208,179)],fill=(126,127,135))
        draw.line([(32,284),(208,159),(384,284)],fill=(145,146,153),width=5)
    else:
        for column in [0,width-39]:
            draw.rectangle((column,0,column+39,height),fill=black)
            for row in range(0,height,10):
                draw.line((column+20,row,column+20,row+5),fill=(60,60,65),width=2)
    pixels=np.asarray(image).astype(float)
    rows,cols=np.indices((height,width))
    weave=1+.054*np.sin(cols*2.5)+.035*np.cos(rows*2.2)
    Image.fromarray(np.clip(pixels*weave[:,:,None],0,255).astype('uint8')).save(folder/(face+'.png'))
