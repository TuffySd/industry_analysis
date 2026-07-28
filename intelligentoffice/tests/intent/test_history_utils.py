from src.intent.history_utils import preserve_attachment_input


def test_preserve_attachment_input_keeps_single_unnumbered_image_tag():
    original = "帮我识别财报<img_url>https://files.example/report.png</img_url>"

    assert preserve_attachment_input(original, "帮我识别财报") == original


def test_preserve_attachment_input_keeps_duplicate_image_tags():
    original = (
        "帮我识别这个财报"
        "<img_url1>https://files.example/report.png</img_url1>"
        "<img_url2>https://files.example/report.png</img_url2>"
    )

    assert preserve_attachment_input(original, "帮我识别两组财报图片") == original


def test_preserve_attachment_input_uses_rewrite_without_attachment():
    assert preserve_attachment_input("原问题", "改写问题") == "改写问题"
