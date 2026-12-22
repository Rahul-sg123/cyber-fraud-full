"""Bounded local extraction. No links, macros, or embedded instructions are followed."""
import io
import os
from pathlib import Path
import sys
import zipfile
from functools import lru_cache

ROOT=Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)


def read_image(image):
    import numpy as np
    if image.width*image.height>24000000:
        raise ValueError()
    image.thumbnail((2000,2000))
    boxes,_=engine()(np.asarray(image.convert('RGB')))
    return ' '.join(box[1] for box in boxes or [])


def extract(data,mime,suffix):
    stream=io.BytesIO(data)
    if mime=='text/plain':
        yield data[:120000].decode('utf8','replace')
    elif mime.startswith('image/'):
        from PIL import Image
        with Image.open(stream) as img:
            yield 'OCR · '+(read_image(img) or 'No readable text')
    elif mime=='application/pdf':
        import pypdfium2 as pdf
        doc=pdf.PdfDocument(data)
        for i in range(min(len(doc),20)):
            page=doc[i]
            text=page.get_textpage().get_text_bounded().strip()
            if not text:
                scale=min(2,1800/max(page.get_size()))
                text=read_image(page.render(scale=scale).to_pil())
            yield f'Page {i+1} · {text or "No readable text"}'
        if len(doc)>20:
            yield 'Only first 20 pages processed.'
    elif suffix in ('.docx','.xlsx'):
        with zipfile.ZipFile(stream) as z:
            if sum(i.file_size for i in z.infolist())>32000000:
                raise ValueError()
        stream.seek(0)
        if suffix=='.docx':
            from docx import Document
            doc=Document(stream)
            for p in doc.paragraphs:
                yield p.text
            for table in doc.tables:
                for row in table.rows:
                    yield ' | '.join(c.text for c in row.cells)
        else:
            import openpyxl
            for sheet in openpyxl.load_workbook(stream,read_only=True,data_only=True):
                for n,row in enumerate(sheet.iter_rows(max_row=500,max_col=40,values_only=True)):
                    if any(v is not None for v in row):
                        yield f'{sheet.title} row {n+1} · '+' '.join(str(v) for v in row if v is not None)
    elif mime.startswith(('audio/','video/')):
        import av
        with av.open(stream,options={'protocol_whitelist':'pipe','format_whitelist':'mov,matroska,wav,mp3,ogg,aac,webm'}) as container:
            audio=bool(container.streams.audio)
            if container.streams.video:
                next_frame=0
                for frame in container.decode(video=0):
                    if frame.width*frame.height>16000000:
                        break
                    if (frame.time or 0)>=next_frame:
                        text=read_image(frame.to_image())
                        if text:
                            yield f'Frame {frame.time or 0:.1f}s · {text}'
                        next_frame+=10
                        if next_frame>=100:
                            break
        if audio:
            from faster_whisper import WhisperModel
            stream.seek(0)
            try:
                model=WhisperModel(os.getenv('WHISPER_MODEL','tiny'),device='cpu',compute_type='int8',
                                   download_root=str(ROOT/'.venv/models'),local_files_only=True)
                segments,_=model.transcribe(stream,beam_size=1,vad_filter=True,clip_timestamps='0,300')
                for seg in segments:
                    yield f'Speech {seg.start:.1f}s · {seg.text}'
            except Exception:
                yield 'Speech unavailable. Check the local model and audio format.'
    else:
        yield 'Unsupported format. Review the original manually.'


if __name__=='__main__':
    parts=[]
    for line in extract(sys.stdin.buffer.read(),sys.argv[1],sys.argv[2]):
        if line.strip():
            parts.append(line.strip())
        if sum(map(len,parts))>=120000:
            break
    sys.stdout.buffer.write('\n'.join(parts)[:120000].encode('utf8'))
