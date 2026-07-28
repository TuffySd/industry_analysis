import base64
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse
import os
import requests
from PIL import Image, ImageDraw
from datetime import datetime
from src.tools.local_tools.base64_to_url_tools import base64ToUrl
import json


def calculate_center_x(bg_width, avatar_width):
    return (bg_width - avatar_width) // 2


def is_url(source):
    parsed = urlparse(str(source))
    return parsed.scheme in {"http", "https"}


def is_base64(source):
    source = str(source).strip()
    if source.startswith("data:image/") and ";base64," in source:
        return True
    if Path(source).exists() or is_url(source):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9+/=\r\n]+", source)) and len(source) > 100


def image_file_to_base64(image_path):
    return f"data:image/png;base64,{base64.b64encode(Path(image_path).read_bytes()).decode("utf-8")}"


def load_image(source):
    source = str(source).strip()

    if is_url(source):
        response = requests.get(source, timeout=30)
        response.raise_for_status()
        return Image.open(BytesIO(response.content)).convert("RGBA")

    if is_base64(source):
        if source.startswith("data:image/") and ";base64," in source:
            source = source.split(",", 1)[1]
        image_bytes = base64.b64decode(source)
        return Image.open(BytesIO(image_bytes)).convert("RGBA")

    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"图片不存在: {path}")
    return Image.open(path).convert("RGBA")


def make_circular_avatar(avatar, target_size):
    # avatar_width, avatar_height = avatar.size
    # if avatar_width != avatar_height:
    #     crop_size = min(avatar_width, avatar_height)
    #     left = 0
    #     upper = 0
    #     right = crop_size
    #     lower = crop_size
    #     # 从下面裁剪，即保留图片上半部分
    #     if avatar_height > avatar_width:
    #         # 宽小于高，从下面裁剪（保持宽度不变，裁剪高度）
    #         lower = crop_size
    #     else:
    #         # 宽大于高，从下面裁剪（保持高度不变，裁剪宽度）
    #         right = crop_size
    #     avatar = avatar.crop((left, upper, right, lower))
    avatar_width, avatar_height = avatar.size
    if avatar_width != avatar_height:
        left = 0
        upper = 0
        right = avatar_width
        lower = avatar_height
        avatar = avatar.crop((left, upper, right, lower))
    avatar_resized = avatar.resize(target_size, Image.Resampling.LANCZOS)
    mask = Image.new("L", target_size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, target_size[0], target_size[1]), fill=255)
    avatar_circular = Image.new("RGBA", target_size, (0, 0, 0, 0))
    avatar_circular.paste(avatar_resized, (0, 0), mask=mask)
    return avatar_circular


def replace_avatar(avatar_source, background_source,  output_path, target_size=(400, 400), x_calculator=calculate_center_x, y=145, remove_background=False):
    bg = load_image(background_source)
    avatar = load_image(avatar_source)
    if remove_background:
        base_dir = Path(__file__).resolve().parent
        os.environ["U2NET_HOME"] = str(base_dir)
        from rembg import remove
        avatar = remove(avatar)

    avatar_circular = make_circular_avatar(avatar, target_size)
    bg_width, _ = bg.size
    x = x_calculator(bg_width, target_size[0])

    bg.paste(avatar_circular, (x, y), mask=avatar_circular)
    output_path = Path(output_path)
    bg.save(output_path, "PNG")
    base64_img = image_file_to_base64(output_path.resolve())
    # 上传新生成的日程图
    base64Info1 = {
        "data": base64_img,
        "name": f"议程卡片{datetime.now().strftime("%Y%m%d%H%M%S")}"
    }
    image_infos = [base64Info1]
    re = json.loads(base64ToUrl(image_infos))
    upload_url = re[0].get("url")
    innerUrl = re[0].get("innerUrl")
    print(f"生成的活动议程卡片内外地址：{innerUrl}")
    os.remove(output_path.resolve())
    return upload_url, base64_img


def replace_avatar_with_rembg(avatar_source, background_source=None, output_path=None, target_size=(400, 400), x_calculator=calculate_center_x, y=140):
    base_dir = Path(__file__).resolve().parent
    if output_path is None:
        output_path = base_dir / f"议程卡片{datetime.now().strftime("%Y%m%d%H%M%S")}.png"
    if background_source is None:
        background_source = image_file_to_base64(base_dir / "活动议程.PNG")
    upload_url, base64_img = replace_avatar(
        avatar_source=avatar_source,
        background_source=background_source,
        output_path=output_path,
        target_size=target_size,
        x_calculator=x_calculator,
        y=y,
        remove_background=True,
    )
    return upload_url, base64_img


def replace_avatar_without_rembg(avatar_source, background_source=None, output_path=None, target_size=(234, 236), x_calculator=calculate_center_x, y=125):
    base_dir = Path(__file__).resolve().parent
    if output_path is None:
        output_path = base_dir / f"议程卡片{datetime.now().strftime("%Y%m%d%H%M%S")}.png"
    if background_source is None:
        background_source = image_file_to_base64(base_dir / "活动议程.PNG")
    upload_url, base64_img = replace_avatar(
        avatar_source=avatar_source,
        background_source=background_source,
        output_path=output_path,
        target_size=target_size,
        x_calculator=x_calculator,
        y=y,
        remove_background=False,
    )
    return upload_url, base64_img


if __name__ == "__main__":
    # 如需要使用抠图方法按以下方式导包
    # 导包 pip install "rembg[cpu]"  # for CPU  或 pip install "rembg[gpu]"  # for NVIDIA/CUDA GPU
    # 导包 pip install numpy==2.2.6
    base_dir = Path(__file__).resolve().parent

    background_source = image_file_to_base64(base_dir / "活动议程.PNG")
    avatar_source = image_file_to_base64(base_dir / "测试.jpg")
    use_rembg = False

    method = replace_avatar_with_rembg if use_rembg else replace_avatar_without_rembg
    upload_url, base64_img = method(
        avatar_source=avatar_source
    )
    output_path = base_dir / f"新日程{datetime.now().strftime("%Y%m%d%H%M%S")}.png"
    # print(base64_img)
    print(upload_url)
