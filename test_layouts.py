"""Test all 5 cover layouts."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from card_generator import render_cover_html, html_to_png

os.makedirs("output", exist_ok=True)
image_paths = [os.path.join("input", f"test_screenshot_{i+1}.png") for i in range(2)]

layouts = ["A", "B", "C", "D", "E"]
for i, layout in enumerate(layouts):
    html = render_cover_html(
        note_title="三年级下册语文教案全套精编",
        product_title="部编版语文三年级下册",
        image_paths=image_paths,
        tags=["教案", "课件", "新课标", "核心素养", "思政融合", "二次备课"],
        subtitle="2026新课标版·全套精编｜核心素养四维目标+思政融合+二次备课留白设计",
        vol=i + 1,
        cover_layout=layout,
    )
    path = f"output/test_layout_{layout}.png"
    html_to_png(html, path)
    size = os.path.getsize(path) // 1024
    print(f"Layout {layout}: OK ({size}KB)")
