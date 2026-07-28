import json
from agentscope.tool import ToolResponse
from agentscope.message import TextBlock
import os
import requests
import uuid
import pandas as pd
import base64
import time
from src.app.config import settings
import shutil
from pandarallel import pandarallel

# ═══════════════════════════════════════════════════════════════════════════════
# 工具实现
# ═══════════════════════════════════════════════════════════════════════════════
good_news_prompt = """
请生成1张浦发银行产品销售喜报图片，背景图片颜色限制为“喜庆红色”，在图片左上方添加1个浦发银行{agency}logo图标（白色，透明背景），logo图标中银行名称英文是 {agency_en} ；然后在图片上方显著位置标注“喜报”字样大标题（标题用大号艺术体），紧挨标题下方添加副标题是“{subtitle}”（用小号粗体字，下方分割线）。图片主体内容信息清晰展示“{keyword}”（金色渐变字），每个要素占一行。在图片最底端添加一行最小号字体的刊名标注“{publication}”（圆角背景）。注意图片主体内容信息中不添加银行logo图标。喜报中所有文字包括标题、刊名、正文、主体内容文字必须清晰准确，不能有错别字；喜报中请不要出现真人等模特照片。
"""


class GenerateGoodNewsTool:
    name = "generate_good_news"
    description = (
        "生成喜报工具"
        "参数 download_url: 文件下载链接，该文件是喜报的素材文件"
        "返回喜报的下载url链接"
    )

    def exec(self, download_url: str = "") -> ToolResponse:
        """执行喜报生成工具
        Args:
            download_url: 文件下载链接，该文件是喜报的素材文件
        Returns: 返回喜报的下载url链接
        """

        if not download_url:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：缺少必要参数 download_url")]
            )

        file_path = self.download_file(download_url)
        data = pd.read_excel(file_path)
        columns = {'序号', '机构', '机构英文名称', '副标题', '期刊', '业务类型', '销售人员1姓名', '销售人员1所属机构',
                   '销售人员2姓名', '销售人员2所属机构', '销售产品名称', '销售金额', '交费类型', '期缴期限',
                   '其他内容备注'}

        col_check = ['机构', '机构英文名称', '副标题', '期刊', '业务类型', '销售人员1姓名', '销售人员1所属机构',
                     '销售产品名称', '销售金额']

        data_col = set(data.columns)

        if not columns.issubset(data_col):
            output = "上传的表格与模板不符"
            return ToolResponse(
                content=[TextBlock(type="text", text=output)]
            )

        mask = data[col_check].isna() | (data[col_check] == "")

        if mask.any().any():

            return ToolResponse(
                content=[TextBlock(type="text", text="喜报模板要素缺失")]
            )

        zip_path, size = self._generate_good_news(file_path)
        template = """
        已为您批量生成销售喜报
        <card>{{"card_type":"text_to_xibaoResult","fileUrl":"{url}", "fileName":"批量生成销售喜报结果.zip", "fileSize": "{size}"}}</card>"""
        card = template.format(url=zip_path, size=size)
        print(card)
        output = ToolResponse(
            content=[TextBlock(type="text", text=card)]
        )

        return output

    def download_file(self, download_url: str, save_dir: str = '/tmp/good_news') -> str:
        """
        下载文件到指定目录
        :param download_url: 文件的下载链接
        :param save_dir: 指定保存的文件夹路径
        """

        # 2. 确保指定的目录存在
        # exist_ok=True 表示如果目录已经存在，不会报错
        os.makedirs(save_dir, exist_ok=True)

        file_name = uuid.uuid4().hex + ".xlsx"

        # 3. 拼接完整的文件路径
        file_path = os.path.join(save_dir, file_name)

        try:
            print(f"开始下载: 喜报文件 ...")
            # 4. 发起 GET 请求
            # stream=True 是关键：它不会立即把整个文件下载到内存中，而是随时准备按需读取
            response = requests.get(download_url, stream=True, timeout=100)

            # 检查 HTTP 状态码，如果不是 200 OK，会抛出异常
            response.raise_for_status()

            # 5. 将内容写入指定路径
            # 'wb' 表示以二进制写模式打开（图片、压缩包、视频等都需要二进制模式）
            with open(file_path, 'wb') as file:
                # 每次读取 8192 字节（8KB）的数据块并写入硬盘
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:  # 过滤掉保持连接（keep-alive）的空块
                        file.write(chunk)

            print(f"✅ 文件已成功保存到: {os.path.abspath(file_path)}")

        except requests.exceptions.RequestException as e:
            print(f"❌ 下载失败，发生错误: {e}")

        return file_path

    def generate_congrats_message(self, row):
        # 处理空值：对单个值判断是否为NaN，转为空字符串
        sales_org1 = str(row['销售人员1所属机构']) if pd.notna(row['销售人员1所属机构']) else ''
        sales_person1 = str(row['销售人员1姓名']) if pd.notna(row['销售人员1姓名']) else ''
        sales_org2 = str(row['销售人员2所属机构']) if pd.notna(row['销售人员2所属机构']) else ''
        sales_person2 = str(row['销售人员2姓名']) if pd.notna(row['销售人员2姓名']) else ''
        product_name = str(row['销售产品名称']) if pd.notna(row['销售产品名称']) else ''
        amount = str(row['销售金额']) if pd.notna(row['销售金额']) else ''
        payment_type = str(row['交费类型']) if pd.notna(row['交费类型']) else ''
        payment_term = str(row['期缴期限']) if pd.notna(row['期缴期限']) else ''
        remarks = str(row['其他内容备注']) if pd.notna(row['其他内容备注']) else ''

        # 替换可能的"nan"字符串（处理转为str后NaN变成"nan"的情况）
        sales_org1 = sales_org1.replace('nan', '')
        sales_person1 = sales_person1.replace('nan', '')
        sales_org2 = sales_org2.replace('nan', '')
        sales_person2 = sales_person2.replace('nan', '')
        product_name = product_name.replace('nan', '')
        amount = amount.replace('nan', '')
        payment_type = payment_type.replace('nan', '')
        payment_term = payment_term.replace('nan', '')
        remarks = remarks.replace('nan', '')

        # 条件1：业务类型是理财或者基金
        if row['业务类型'] in ['理财', '基金']:
            message = f"恭喜{sales_org1}\n {sales_person1}\n 销售{product_name}\n {amount}\n {remarks} "
            return message

        # 业务类型是保险的情况
        elif row['业务类型'] == '保险':
            # 条件2-4：交费类型是趸交或趸缴
            if payment_type in ['趸交', '趸缴']:
                # 条件2：销售机构名称2为空
                if not sales_org2:
                    message = f"恭喜{sales_org1}\n {sales_person1}\n 销售{product_name}\n {amount}\n {remarks} "
                else:
                    # 条件3：销售机构名称1与销售机构名称2相同
                    if sales_org1 == sales_org2:
                        message = f"恭喜{sales_org1}\n {sales_person1} 、 {sales_person2}\n 销售{product_name}\n {amount}\n {remarks} "
                    # 条件4：销售机构名称1与销售机构名称2不同
                    else:
                        message = f"恭喜{sales_org1} {sales_org2}\n {sales_person1} 、 {sales_person2}\n 销售{product_name}\n {amount}\n {remarks} "
                return message

            # 条件5-7：交费类型是期缴或期交
            elif payment_type in ['期缴', '期交', '年交']:
                # 条件5：销售机构名称2为空
                if not sales_org2:
                    message = f"恭喜{sales_org1}\n {sales_person1}\n 销售{product_name}\n {amount}×{payment_term}\n {remarks} "
                else:
                    # 条件6：销售机构名称1与销售机构名称2相同
                    if sales_org1 == sales_org2:
                        message = f"恭喜{sales_org1}\n {sales_person1} 、 {sales_person2}\n 销售{product_name}\n {amount}×{payment_term}\n {remarks} "
                    # 条件7：销售机构名称1与销售机构名称2不同
                    else:
                        message = f"恭喜{sales_org1} {sales_org2}\n {sales_person1} 、 {sales_person2}\n 销售{product_name}\n {amount}×{payment_term}\n {remarks} "
                return message

        # 默认情况
        return f"恭喜{sales_org1}\n {sales_person1}\n 销售{product_name}\n {amount}\n {remarks} "

    def _generate_good_news(self, file_path):
        pandarallel.initialize(nb_workers=settings.GOOD_NEWS_CON_NUM, progress_bar=True)

        data = pd.read_excel(file_path)
        data = data.iloc[0:6, ]

        if os.path.exists(file_path):
            os.remove(file_path)

        data['喜报提示词'] = data.apply(self.generate_congrats_message, axis=1)
        data['总喜报提示词'] = data.apply(
            lambda row: {"good_new_prompt": good_news_prompt.format(agency=row['机构'], agency_en=row['机构英文名称'],
                                                                    publication=row['期刊'],
                                                                    subtitle=row['副标题'],
                                                                    keyword=row['喜报提示词'].replace("\n", "")),
                         "image_name": row['机构'] + row["销售人员1姓名"] + str(int(time.time() * 1000)) + ".png"},
            axis=1)

        self.save_path = "/tmp/good_news/" + uuid.uuid4().hex

        data['总喜报提示词'].parallel_apply(self.good_news_fun)

        zip_path = shutil.make_archive(self.save_path, "zip", self.save_path)
        url, size = self.file_upload(zip_path)

        if os.path.exists(self.save_path):
            shutil.rmtree(self.save_path)

        if os.path.exists(zip_path):
            os.remove(zip_path)

        return url, size

    def good_news_fun(self, row):

        base64 = self.model(row['good_new_prompt'])
        self.pic_save(base64, self.save_path, row['image_name'])

    def file_upload(self, file_path):

        # 定义文件和JSON数据
        files = {'files': open(file_path, 'rb')}
        data = {'jsonBody': json.dumps({"service": "upload_file"})}

        response = requests.post(settings.FILE_UPLOAD_URL, files=files, data=data)

        upload_url = response.json()["data"]["fileInfos"][0]['url']
        size = response.json()["data"]["fileInfos"][0]['size']
        files['files'].close()

        return upload_url, size

    def pic_save(self, image_base64: str, save_path: str, pic: str):
        if not os.path.exists(save_path):
            os.mkdir(save_path)

        image = os.path.join(save_path, pic)
        image_data = base64.b64decode(image_base64)

        with open(image, "wb") as file:
            file.write(image_data)

        print(f"喜报图片{image}生成成功")

    def model(self, prompt: str):

        # 配置参数
        headers = {
            "Authorization": settings.QWEN_API_KEY,  # 注意：通常 Authorization 格式为 Bearer <token>
            "Content-Type": "application/json"
        }

        payload = {
            "prompt": prompt,
            "model": "qwen-image",
            "size": "9:16",
            "num_inference_steps": 30
        }

        try:
            response = requests.post(settings.QWEN_IMAGE_URL, headers=headers, json=payload)
            response.raise_for_status()

            # 解析响应
            base64 = response.json()["data"][0]["b64_json"]
            print("请求成功！")
            print("响应内容:")
            return base64

        except requests.exceptions.RequestException as e:
            print(f"请求失败: {e}")
            if hasattr(e, 'response') and e.response is not None:
                print(f"错误详情: {e.response.json()}")


def register_good_news_generate_tools(toolkit) -> None:
    """注册喜报生成工具 Toolkit

    Args:
        toolkit: AgentScope 的 Toolkit 实例
    """
    generate_good_news_tool = GenerateGoodNewsTool()

    toolkit.register_tool_function(
        tool_func=generate_good_news_tool.exec,
        func_name=generate_good_news_tool.name,
        func_description=generate_good_news_tool.description,
    )
    print(f"   🏢 注册喜报生成工具: {generate_good_news_tool.name} ✓")
