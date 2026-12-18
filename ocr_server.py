# encoding=utf-8
import io
from PIL import Image
import argparse
import base64
import json

import ast
import operator
import re
import ddddocr
from flask import Flask, request, make_response

parser = argparse.ArgumentParser(description="使用ddddocr搭建的最简api服务")
parser.add_argument("-p", "--port", type=int, default=9898)
parser.add_argument("--ocr", action="store_true", help="开启ocr识别")
parser.add_argument("--old", action="store_true", help="OCR是否启动旧模型")
parser.add_argument("--det", action="store_true", help="开启目标检测")

args = parser.parse_args()

app = Flask(__name__)


class Server(object):
    def __init__(self, ocr=True, det=False, old=False):
        self.ocr_option = ocr
        self.det_option = det
        self.old_option = old
        self.ocr = None
        self.det = None
        if self.ocr_option:
            print("ocr模块开启")
            if self.old_option:
                print("使用OCR旧模型启动")
                self.ocr = ddddocr.DdddOcr(old=True, show_ad=False)
            else:
                print("使用OCR新模型启动，如需要使用旧模型，请额外添加参数  --old开启")
                self.ocr = ddddocr.DdddOcr(show_ad=False)
        else:
            print("ocr模块未开启，如需要使用，请使用参数  --ocr开启")
        if self.det_option:
            print("目标检测模块开启")
            self.det = ddddocr.DdddOcr(det=True, show_ad=False)
        else:
            print("目标检测模块未开启，如需要使用，请使用参数  --det开启")

    def classification(self, img: bytes, set_ranges=None):
        if self.ocr_option:
            if set_ranges is not None:
                if isinstance(set_ranges, str) and set_ranges.isdigit():
                    set_ranges = int(set_ranges)
                ranges_map = {
                    0: "纯数字 0-9",
                    1: "纯小写英文 a-z",
                    2: "纯大写英文 A-Z",
                    3: "小写英文 + 大写英文",
                    4: "小写英文 + 数字",
                    5: "大写英文 + 数字",
                    6: "小写英文 + 大写英文 + 数字",
                    7: "默认字符库 - 小写英文 - 大写英文 - 数字",
                }
                print("设置OCR识别范围为：", ranges_map.get(set_ranges, set_ranges))
                self.ocr.set_ranges(set_ranges)
            result = self.ocr.classification(img)
            print("辨識結果：", result)
            return result
        else:
            raise Exception("ocr模块未开启")

    def calc(self, img: bytes, set_ranges=None):
        raw_text = self.classification(img, set_ranges=set_ranges)
        print("算式:", raw_text)
        return _eval_arithmetic(raw_text)

    def detection(self, img: bytes):
        if self.det_option:
            return self.det.detection(img)
        else:
            raise Exception("目标检测模块模块未开启")

    def slide(self, target_img: bytes, bg_img: bytes, algo_type: str):
        dddd = self.ocr or self.det or ddddocr.DdddOcr(ocr=False)
        if algo_type == 'match':
            return dddd.slide_match(target_img, bg_img)
        elif algo_type == 'compare':
            return dddd.slide_comparison(target_img, bg_img)
        else:
            raise Exception(f"不支持的滑块算法类型: {algo_type}")

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast_node(node):
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        return _BIN_OPS[type(node.op)](_eval_ast_node(node.left), _eval_ast_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_ast_node(node.operand))
    raise ValueError("Unsupported expression")


def _eval_arithmetic(raw_text: str) -> str:
    normalized = raw_text
    for src, dst in (("×", "*"), ("x", "*"), ("X", "*"), ("÷", "/"), ("＋", "+"), ("－", "-"), ("o", "0")):
        normalized = normalized.replace(src, dst)
    match = re.match(r"^\s*(\d{1,2})\s*([+\-*/])\s*(\d{1,2})", normalized)
    if not match:
        return raw_text
    expr = f"{match.group(1)}{match.group(2)}{match.group(3)}"
    try:
        tree = ast.parse(expr, mode="eval")
        result = _eval_ast_node(tree)
    except Exception:
        return raw_text
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return str(result)


server = Server(ocr=not args.ocr, det=args.det, old=args.old) if all([not args.ocr, not args.det]) else Server(ocr=args.ocr, det=args.det, old=args.old)

def _build_cors_preflight_response():
    response = make_response()
    response.headers.add("Access-Control-Allow-Origin", "*")
    response.headers.add("Access-Control-Allow-Headers", "*")
    response.headers.add("Access-Control-Allow-Methods", "*")
    return response

def add_white_background_to_base64(base64_str):
    # 1. Handle and remove the data URI header if present
    header = ""
    if "," in base64_str:
        header, base64_str = base64_str.split(",", 1)
        header += ","  # Keep the header to prepend it later

    # 2. Decode Base64 string to bytes and open the image
    image_bytes = base64.b64decode(base64_str)
    img = Image.open(io.BytesIO(image_bytes))

    # 3. Process if image has transparency or alpha channel
    if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
        # Convert to RGBA to ensure we have a reliable alpha channel
        img = img.convert("RGBA")
        
        # Create a solid white background image of the exact same size
        background = Image.new("RGBA", img.size, (255, 255, 255, 255))
        
        # Composite the image over the background using the alpha channel as mask
        final_img = Image.alpha_composite(background, img)
        
        # Convert back to RGB (drops the alpha channel since it is now fully opaque)
        final_img = final_img.convert("RGB")
    else:
        # If no alpha channel, conversion is skipped to save performance
        final_img = img.convert("RGB")

    # 4. Save the final image to bytes as JPEG or PNG
    output_buffer = io.BytesIO()
    # JPEG does not support alpha, making it smaller for non-transparent images
    final_img.save(output_buffer, format="JPEG", quality=90)
    
    # 5. Encode back to Base64 string
    output_bytes = output_buffer.getvalue()
    new_base64_str = base64.b64encode(output_bytes).decode('utf-8')

    # Return with the correct header if the input had one
    if header:
        return f"data:image/jpeg;base64,{new_base64_str}"
    return new_base64_str

def get_img(request, img_type='file', img_name='image'):
    if img_type == 'b64':
        try: # json str of multiple images
            request_base64_str = request.get_data(as_text=True)
            img = add_white_background_to_base64(request_base64_str)
        except Exception as e: # just base64 of single image
            print("Exception:", e)
            pass
    else:
        img = request.files.get(img_name).read()
    return img


def set_ret(result, ret_type='text'):
    if ret_type == 'json':
        if isinstance(result, Exception):
            return json.dumps({"status": 200, "result": "", "msg": str(result)})
        else:
            return json.dumps({"status": 200, "result": result, "msg": ""})
        # return json.dumps({"succ": isinstance(result, str), "result": str(result)})
    else:
        if isinstance(result, Exception):
            return ''
        else:
            return (str(result).strip(),{"Access-Control-Allow-Origin": "*"})


@app.route('/<opt>/<img_type>', methods=['POST', 'OPTIONS'])
@app.route('/<opt>/<img_type>/<ret_type>', methods=['POST', 'OPTIONS'])
@app.route('/<opt>/<img_type>/<ret_type>/<set_ranges>', methods=['POST', 'OPTIONS'])
def ocr(opt, img_type='file', ret_type='text', set_ranges=None):
    if request.method == "OPTIONS": # CORS preflight
        return _build_cors_preflight_response()
    try:
        img = get_img(request, img_type)
        if opt == 'ocr':
            result = server.classification(img, set_ranges=set_ranges)
        elif opt == 'det':
            result = server.detection(img)
        elif opt == 'calc':
            result = server.calc(img, set_ranges=set_ranges)
        else:
            raise ValueError(f"<opt={opt}> is invalid")
        return set_ret(result, ret_type)
    except Exception as e:
        return set_ret(e, ret_type)

@app.route('/slide/<algo_type>/<img_type>', methods=['POST'])
@app.route('/slide/<algo_type>/<img_type>/<ret_type>', methods=['POST'])
def slide(algo_type='compare', img_type='file', ret_type='text'):
    try:
        target_img = get_img(request, img_type, 'target_img')
        bg_img = get_img(request, img_type, 'bg_img')
        result = server.slide(target_img, bg_img, algo_type)
        return set_ret(result, ret_type)
    except Exception as e:
        return set_ret(e, ret_type)

@app.route('/ping', methods=['GET'])
def ping():
    return "pong"


if __name__ == '__main__':
    app.run(host="0.0.0.0", port=args.port)
