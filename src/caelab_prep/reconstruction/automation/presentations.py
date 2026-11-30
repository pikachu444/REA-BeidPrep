"""Create editable presentation reports from read-only user templates."""
from __future__ import annotations
from io import BytesIO
import os
from pathlib import Path
import tempfile
import zipfile
from ...cae_core import PrepError


class PresentationAutomation:
    actions={'presentation.templates':{'read_level':'local','write':False,'long':False},
             'presentation.create':{'read_level':'full','write':True,'long':False}}
    schemas={
        'presentation.templates':{'type':'object','properties':{},'additionalProperties':False},
        'presentation.create':{'type':'object','properties':{'file':{'type':'string'},'template':{'type':'string'},
            'slides':{'type':'array','minItems':1,'items':{'type':'object'}}},'required':['file','slides'],'additionalProperties':False}}

    def __init__(self,host,policy):self.host=host;self.policy=policy

    def dispatch(self,action,params):
        if not isinstance(params,dict):raise PrepError('invalid_request','Presentation arguments must be an object.')
        if action=='presentation.templates':
            if params:raise PrepError('invalid_request','Template listing takes no arguments.')
            return {'templates':[f for f in self.policy.list_files(template=True) if f['type']=='.pptx']}
        if action!='presentation.create':raise PrepError('method_not_found','Unknown presentation action.')
        if set(params)-{'file','template','slides'} or not {'file','slides'}<=set(params):raise PrepError('invalid_request','Supply an output name and slide records.')
        target=self.policy.resolve_file(params['file'],write=True)
        if target.suffix.lower()!='.pptx':raise PrepError('invalid_file','The output must be a .pptx file.')
        template=self.policy.resolve_file(params['template'],template=True) if params.get('template') else None
        if template and target==template:raise PrepError('file_readonly','A presentation template cannot be overwritten.')
        return self._create(target,template,params['slides'],params['file'])

    def _image(self,record):
        if not isinstance(record,dict) or set(record)-{'capture_id','file','provenance','alt'}:raise PrepError('invalid_request','Invalid report image record.')
        if ('capture_id' in record)==('file' in record):raise PrepError('invalid_request','Choose one application capture or an explicitly sourced image file.')
        if 'capture_id' in record:
            item=self.policy.artifacts.get(record['capture_id'])
            if item is None or item.get('mime_type')!='image/png':raise PrepError('image_provenance','The application capture is not available in this connection.')
            raw=item['bytes'];source={'capture_id':record['capture_id'],'source':item['source']}
        else:
            if record.get('provenance')!={'kind':'user'}:raise PrepError('image_provenance','A file image needs explicit user provenance.')
            path=self.policy.resolve_file(record['file']);raw=path.read_bytes();source={'file':record['file'],'kind':'user'}
        from PIL import Image
        try:
            with Image.open(BytesIO(raw)) as image:
                image.verify()
        except Exception as exc:raise PrepError('invalid_image','The image cannot be decoded.') from exc
        return raw,source

    def _create(self,target,template,slides,relative_name):
        from pptx import Presentation
        from pptx.util import Inches,Pt
        if not isinstance(slides,list) or not slides:raise PrepError('invalid_request','Provide at least one slide.')
        presentation=Presentation(str(template)) if template else Presentation()
        initial=len(presentation.slides);prepared=[]
        for item in slides:
            if not isinstance(item,dict) or set(item)-{'title','points','table','images','notes','layout'}:raise PrepError('invalid_request','Invalid slide record.')
            if not isinstance(item.get('title'),str) or not isinstance(item.get('notes',''),str):raise PrepError('invalid_request','Slide title and notes must be text.')
            points=item.get('points',[])
            if not isinstance(points,list) or not all(isinstance(p,str) for p in points):raise PrepError('invalid_request','Slide points must be text.')
            layout=item.get('layout',6 if len(presentation.slide_layouts)>6 else 0)
            if type(layout) is not int or not 0<=layout<len(presentation.slide_layouts):raise PrepError('invalid_request','Unknown template slide layout.')
            table=item.get('table')
            if table is not None and (not isinstance(table,list) or not table or not all(isinstance(r,list) and len(r)==len(table[0]) and len(r)>0 and all(type(c) in (str,int,float) for c in r) for r in table)):
                raise PrepError('invalid_request','A table needs rectangular scalar rows.')
            images=item.get('images',[])
            if not isinstance(images,list):raise PrepError('invalid_request','Slide images must be a list.')
            prepared.append((item,layout,[self._image(r) for r in images]))
        width,height=presentation.slide_width,presentation.slide_height
        margin=int(width*.05);usable=width-2*margin;title_h=int(height*.13)
        image_sources=[]
        for item,layout,images in prepared:
            slide=presentation.slides.add_slide(presentation.slide_layouts[layout])
            title=slide.shapes.title
            if title is None:title=slide.shapes.add_textbox(margin,int(height*.04),usable,title_h)
            title.text=item['title']
            for p in title.text_frame.paragraphs:
                for r in p.runs:r.font.size=Pt(26)
            y=int(height*.2);bottom=height-int(height*.06)
            pieces=int(bool(item.get('points')))+int(bool(item.get('table')))+int(bool(images))
            cell_h=(bottom-y)//max(pieces,1)
            if item.get('points'):
                box=slide.shapes.add_textbox(margin,y,usable,cell_h);tf=box.text_frame;tf.word_wrap=True
                for index,text in enumerate(item['points']):
                    p=tf.paragraphs[0] if index==0 else tf.add_paragraph();p.text=text;p.font.size=Pt(18)
                y+=cell_h
            if item.get('table'):
                values=item['table'];table=slide.shapes.add_table(len(values),len(values[0]),margin,y,usable,cell_h).table
                for i,row in enumerate(values):
                    for j,value in enumerate(row):
                        table.cell(i,j).text=str(value)
                        for p in table.cell(i,j).text_frame.paragraphs:p.font.size=Pt(12)
                y+=cell_h
            if images:
                from PIL import Image
                box_w=usable//len(images)
                for index,(raw,source) in enumerate(images):
                    with Image.open(BytesIO(raw)) as picture:iw,ih=picture.size
                    scale=min(box_w/iw,cell_h/ih);w=max(1,int(iw*scale));h=max(1,int(ih*scale))
                    slide.shapes.add_picture(BytesIO(raw),margin+index*box_w+(box_w-w)//2,y+(cell_h-h)//2,width=w,height=h)
                    image_sources.append(source)
            if item.get('notes'):slide.notes_slide.notes_text_frame.text=item['notes']
        target.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix='.presentation-',suffix='.pptx',dir=target.parent);os.close(fd)
        try:
            presentation.save(name)
            with zipfile.ZipFile(name) as archive:
                bad=archive.testzip()
                if bad:raise PrepError('invalid_presentation','Generated presentation contains a corrupt part.')
            verified=Presentation(name)
            if len(verified.slides)!=initial+len(slides):raise PrepError('invalid_presentation','Slide verification failed.')
            # Windows requires write access when flushing the completed package.
            with open(name,'r+b') as stream:os.fsync(stream.fileno())
            os.replace(name,target)
        finally:
            if os.path.exists(name):os.unlink(name)
        return {'file':relative_name,'added_slides':len(slides),'total_slides':initial+len(slides),'images':image_sources,
                'editable_text_and_tables':True,'package_verified':True,'powerpoint_runtime_verified':False}
