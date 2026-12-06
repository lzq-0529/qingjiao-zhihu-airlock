import io

def image_pdf(raw):
    from PIL import Image, ImageSequence, ImageOps
    import pymupdf
    if not raw:
        raise ValueError("图片文件为空")
    document=pymupdf.open()
    try:
        try:
            with Image.open(io.BytesIO(raw)) as image:
                thumbnail=None
                for frame in ImageSequence.Iterator(image):
                    frame=ImageOps.exif_transpose(frame).convert('RGB')
                    buf=io.BytesIO();frame.save(buf,format='PNG');encoded=buf.getvalue()
                    if thumbnail is None:thumbnail=encoded
                    page=document.new_page(width=frame.width,height=frame.height)
                    page.insert_image(page.rect,stream=encoded)
        except Exception as exc:
            raise ValueError("无法读取图片文件：文件已损坏或格式不受支持") from exc
        if thumbnail is None or len(document) == 0:
            raise ValueError("无法读取图片文件：文件已损坏或格式不受支持")
        return document.tobytes(deflate=True),thumbnail
    finally:document.close()
