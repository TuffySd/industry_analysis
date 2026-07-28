"""
QA生成相关本地工具（Mock实现）

"""
import os
import zipfile
import xml.etree.ElementTree as ET
import re
import requests
import json
from typing import List, Dict, Tuple, Any
import time
from collections import defaultdict
import json
from typing import Any, Dict

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock


# ═══════════════════════════════════════════════════════════════════════════════
# Mock 数据
# ═══════════════════════════════════════════════════════════════════════════════

# 用户输入的文档
MOCK_CONTEXT_DATA = [
    {"context": '''一、	纸质材料要求
请项目组提前自查确认纸质材料，具体可详见“支付申请单”附件提交要求。
数据管理部支付申请由数据管理部推进，可联系阮强老师、董朱珺老师。
当前支付申请单积压较多，后续将按照顺序逐一推进线上流程，请耐心等待，谢谢~

纸质材料	材料要求	提交要求
1	合同支付审核表	分管领导审批后，IPMP自动生成，请至“附件”处下载并打印。	每期支付提供
2	发票	1.如果使用电子发票，IPMP需要上传电子发票原件PDF，并打印提交纸质材料；
2.纸质发票，每张发票都需要加盖发票专用章，不可漏盖；
3.发票开票税率需要与合同保持一致，如与合同不一致需要提供《税率变更说明》；
4.需要保持纸质发票票面整洁，不能有油渍、水渍。
5.发票开票时间如果大于三个月，需要在ipmp流转意见中写明发票开票时间大于三个月说明；
6.电子发票需通过财务集约化系统网站上传电子发票PDF录入。增值税专用发票需通过财务集约化系统扫描或者拍照录入（不推荐手输发票录入，如手输录入发票需要填写所有信息，并确认IPMP支付单中“发票信息”可点击查看详情）。
 

3	付款申请函原件	1.合同名称、总金额和本次实际支付金额，需要确保付款申请函中大写金额正确；
2.公司收款帐户信息；
3.其他需要说明的情况（如税率调整、工作量变更等导致实际支付金额与合同约定支付金额不符的情况）；
4.公司加盖公章（物理章）。	
4	合同关键页扫描件	1.合同封面页（含合同编号）；
2.首页（有甲乙方名称页）；
3.服务期页（含合同服务期限）；
4.合同总金额及付款方式页；
5.乙方收款帐户页；
6.双方用印签章页；
7.采购清单页（若是软硬件合同，需提供，且要有乙方用印、项目经理手签）。	第1期支付提供
5	其他	公司更名材料或账户变更说明函等	如有，请提供
注：无需提交纸质版《合同签署签报》、《服务总结报告》、《服务评估报告》、《维护服务报告》等材料。
二、	支付常见问题
1、	发票未正确关联财务集约化平台：
（1）	确认IPMP支付单中“发票信息”可点击查看详情；
（2）	电子发票：在电脑端通过：财务集约化平台（http://e-accounting.spdb.com/caiwugongxiang）→ 我的票夹 → 电子发票原件上传（上传PDF/OFD版本）；
（3）	增值税专用发票需通过财务集约化系统扫描或者拍照录入（不推荐手输发票录入，如手输录入发票需要填写所有信息）。
 
2、	各项活动时间顺序有误：请认真核对各项活动的时间顺序，如厂商完成阶段服务后，再提供《服务总结报告》，然后甲方签发《服务评估报告》，最终进行付款申请、开具发票，因此以上各项材料的落款时间应顺序开展，不能出现时间倒排情况。
3、	合同关键页缺失：详见“一、纸质材料要求”。
4、	《付款申请函》应关注：
（1）	提供盖有乙方公章的原件，非电子签章、打印材料。
（2）	确认付款期次、金额、时间。
5、	应在《付款申请函》中明确以下特殊情况：详见“一、纸质材料要求”
（1）	税率调整；
（2）	工作量变更等导致实际支付金额与合同约定支付金额不符的情况。
6、	公司更名：应提供
（1）	盖有公章的《公司更名说明》原件；
（2）	营业执照复印件。
7、	若合同涉及向原厂采购：每期支付都需要提供原厂下单证明材料
8、	硬件合同在“产品质量验收”阶段：应提供《实物资产入库单》
9、	软硬件合同：若“产品到货”时间晚于合同约定时间，请在流转意见中补充原因。
10、	发起支付申请时，若发票开票时间超过三个月：需要在ipmp流转意见中说明原因。
11、	《服务评估报告》：上传word版即可，无需手签或盖章，评价栏须有服务情况的详细描述。
12、	IPMP附件《维护服务报告》、《服务总结报告》：应上传盖有公章的报告。
13、	IPMP附件《清稿版合同（PDF）》：为经合同会签后定稿合同，格式需为PDF，非扫描版。
14、	合同签署签报/联系单/邮件：为合同相关的审批/会签同意件，非预算相关材料。


三、	科技发展部材料交换方式
1、	线下交换： 
地点：F栋10层
联系人：王春芳（wangcf4）
 

2、	快递交换：
地点：上海市 浦东新区 博青路139号 浦银中心F楼10层
收件人：王春芳
联系电话：021- 31867261

'''
    },

]




# ═══════════════════════════════════════════════════════════════════════════════
# 工具实现
# ═══════════════════════════════════════════════════════════════════════════════


class DOCCUTTool:
    """文档切片工具（Mock）

    """

    name = "doc_cut"
    description = (
        "文档切片"
    )

    def execute(self) :
        """执行会议室权限查询

        Args:
            document:文档内容

        Returns:
            ToolResponse 包含切片后的文档内容
        """
        # 解析参数
        try:

            text_data = document



            chunk_size=1500


            if len(text_data) <= chunk_size:
                return [text_data], {
            "type": "object",
            "properties": {
                "total_chunks": {"type": "integer"},
                "total_characters": {"type": "integer"},
                "average_chunk_size": {"type": "integer"},
                "max_chunk_size": {"type": "integer"},
                "min_chunk_size": {"type": "integer"}
            }
            }
            
            chunks = []
            start = 0
            iteration_count = 0
            max_iterations = 1000
            
            # 存储每个块的大小用于统计
            chunk_sizes = []
            
            while start < len(text_data) and iteration_count < max_iterations:
                iteration_count += 1
                
                # 尽量在句子边界处分割
                end = start + chunk_size
                if end < len(text_data):
                    # 找最近的符号
                    for split_char in ['。', '；', '！', '？', '\n', ' ', '']:
                        split_pos = text_data.rfind(split_char, start, end)
                        if split_pos != -1 and split_pos > start + chunk_size // 2:
                            end = split_pos + len(split_char)
                            break
                
                chunk_text = text_data[start:end]
                chunks.append(chunk_text)
                chunk_sizes.append(len(chunk_text))
                
                start = end
            
            # 如果达到最大迭代次数，添加剩余文本
            if start < len(text_data) and iteration_count >= max_iterations:
                print(f"  警告: 达到最大迭代次数，剩余文本将被合并为一个块")
                remaining_text = text_data[start:]
                chunks.append(remaining_text)
                chunk_sizes.append(len(remaining_text))
            
            # 计算统计信息
            total_characters = sum(chunk_sizes)
            average_chunk_size = total_characters / len(chunks) if chunks else 0
            
            stats = {
                'total_chunks': len(chunks),
                'total_characters': total_characters,
                'average_chunk_size': round(average_chunk_size, 2),
                'max_chunk_size': max(chunk_sizes) if chunk_sizes else 0,
                'min_chunk_size': min(chunk_sizes) if chunk_sizes else 0,
                'original_text_length': len(text_data)
            }

            if not chunks:
                return {
                    'chunk_results': [],
                    'total_chunks': 0,
                    'summary': '没有文本块可遍历'
                }
            
            chunk_results = []
            
            print(f"开始遍历文本块，共 {len(chunks)} 个块:")
            print("-" * 50)
            
            # 遍历所有文本块
            for i, chunk in enumerate(chunks, start=1):
                
                # 计算块统计信息
                chunk_stats = {
                    'chunk_index': i,
                    'content': chunk,  
                    'character_count': len(chunk),
                    'word_count': len(chunk.split()),  
                    'line_count': chunk.count('\n') + 1  
                }
                
                chunk_results.append(chunk_stats)

            content=chunk_results
            return ToolResponse(content)
        except :

        # 构造 Mock 响应
            content = ''' 一、	纸质材料要求
    请项目组提前自查确认纸质材料，具体可详见“支付申请单”附件提交要求。
    数据管理部支付申请由数据管理部推进，可联系阮强老师、董朱珺老师。
    当前支付申请单积压较多，后续将按照顺序逐一推进线上流程，请耐心等待，谢谢~

    纸质材料	材料要求	提交要求
    1	合同支付审核表	分管领导审批后，IPMP自动生成，请至“附件”处下载并打印。	每期支付提供
    2	发票	1.如果使用电子发票，IPMP需要上传电子发票原件PDF，并打印提交纸质材料；
    2.纸质发票，每张发票都需要加盖发票专用章，不可漏盖；
    3.发票开票税率需要与合同保持一致，如与合同不一致需要提供《税率变更说明》；
    4.需要保持纸质发票票面整洁，不能有油渍、水渍。
    5.发票开票时间如果大于三个月，需要在ipmp流转意见中写明发票开票时间大于三个月说明；
    6.电子发票需通过财务集约化系统网站上传电子发票PDF录入。增值税专用发票需通过财务集约化系统扫描或者拍照录入（不推荐手输发票录入，如手输录入发票需要填写所有信息，并确认IPMP支付单中“发票信息”可点击查看详情）。
    

    3	付款申请函原件	1.合同名称、总金额和本次实际支付金额，需要确保付款申请函中大写金额正确；
    2.公司收款帐户信息；
    3.其他需要说明的情况（如税率调整、工作量变更等导致实际支付金额与合同约定支付金额不符的情况）；
    4.公司加盖公章（物理章）。	
    4	合同关键页扫描件	1.合同封面页（含合同编号）；'''

        return ToolResponse(content)



def register_qa_generation_tools(toolkit) -> None:
    """注册会议室相关工具到 Toolkit

    Args:
        toolkit: AgentScope 的 Toolkit 实例
    """
    doc_cut_tool = DOCCUTTool()

    toolkit.register_tool_function(
        tool_func=doc_cut_tool.execute,
        func_name=doc_cut_tool.name,
        func_description=doc_cut_tool.description,
    )
    print(f"   🏢 注册文档切片工具: {doc_cut_tool.name} ✓")

