import ast
import json
import re

def merge_scenes(last_scene, current_scene):
    if last_scene or current_scene:
        return current_scene

    # 1. 提取 current_scene 中 maching 为 true 的元素
    current_scene_ex_arr = [scene for scene in current_scene if scene.get('matching') == "TRUE"]

    # 如果没有匹配的场景，返回空数组
    if not current_scene_ex_arr:
        return []

    # 结果数组
    result = []

    # 2. 循环 current_scene_ex_arr
    for current_scene_single in current_scene_ex_arr:
        # 获取当前场景的 scene 值
        scene_name = current_scene_single.get("scene")

        # 根据 scene 从 last_scene 中找到对应元素
        last_scene_single = next((scene for scene in last_scene if scene.get("scene") == scene_name), None)

        # 如果没有找到对应的 last_scene 元素，跳过
        if not last_scene_single:
            result.append(current_scene_single)
            continue

        # 获取 current_scene_single 的 key-value 字符串，跳过 scene 和 description 字段，以及 value 为 "缺失" 的字段
        current_single_str = "-".join(
            f"{key}-{current_scene_single[key]}"
            for key in current_scene_single.keys()
            if key not in ["scene", "description", "matching"] and current_scene_single[key] != "缺失"
        )

        # 按照 current_scene_single 的 key 顺序获取 last_scene_single 的 key-value 字符串，同样跳过 value 为 "缺失" 的字段
        last_single_str = "-".join(
            f"{key}-{last_scene_single.get(key, '缺失')}"
            for key in current_scene_single.keys()
            if key not in ["scene", "description", "matching"] and current_scene_single[key] != "缺失"
        )

        # 3. 比较两个字符串是否完全相等
        if current_single_str == last_single_str:
            # 填充 current_scene_single 中的缺失字段
            for key in current_scene_single.keys():
                if key not in ["scene", "description", "matching"] and current_scene_single[key] == "缺失":
                    current_scene_single[key] = last_scene_single.get(key, "缺失")

        # 不管是否相等，都将 current_scene_single 加入结果数组
        result.append(current_scene_single)

    return result


def get_missing_field_prompt(result_array, template_array):
    """
    获取缺失词槽的第一条提示语
    :param result_array: 从之前方法得到的 JSON 数组
    :param template_array: 反问模版数组
    :return: 缺失词槽的第一条提示语，如果没有缺失词槽返回空字符串
    """
    # 初始化返回数组
    prompts = []

    # 1. 筛选 result_array 中 maching 为 true 的元素
    matching_elements = [item for item in result_array if item.get('matching') == True]

    # 2. 循环处理每个 matching_element
    for element in matching_elements:
        # 获取当前场景的 scene 值
        scene_name = element.get("scene")

        # 在模板中找到对应的 scene 元素
        template_element = next((template for template in template_array if template.get("scene") == scene_name), None)

        # 如果没有找到对应的模板，跳过
        if not template_element:
            continue

        # 3. 循环当前元素的字段，检查 value 是否为 "缺失"
        for key, value in element.items():
            if value == "缺失" and key not in ["scene", "description", "matching"]:
                # 从模板中取出对应 key 的提示语
                prompt = template_element.get(key)
                if prompt:
                    prompts.append(prompt)

    # 返回 prompts 的第一条提示语，或空字符串
    return prompts[0] if prompts else ""


def is_in_keywords(question, keywords):
    return any(keyword in question for keyword in keywords)


def is_history_in_scene(data):
    """
    判断数组中是否存在 matching=True 且任意字段的值为 '缺失'

    :param data: list 字典数组
    :return: bool 是否有符合条件的元素
    """
    try:

        data_list = ast.literal_eval(data)
        if not isinstance(data_list,list):
            return False
        for item in data_list:
            # 筛选 matching=True 的元素
            if item.get('matching') == True:
                # 判断该元素中是否有值为 "缺失"
                if '缺失' in item.values():
                    return True
        return False
    except Exception as e:
        return False

# 解析字符串并获取反问句
def get_missing_slot_questions(input_string, scene_data):
    # 用 "-" 分割字符串
    parts = input_string.split("-")

    # 提取场景和槽位信息
    scene_name = parts[0]  # 第一个部分是场景
    slot_values = parts[1:]  # 剩余部分是槽位的值

    # 找到对应场景的槽位定义
    scene = next((item for item in scene_data if item["scene"] == scene_name), None)
    if not scene:
        return "无匹配"

    # 查找缺失词槽的位置并获取反问句
    missing_questions = []
    for i, slot_value in enumerate(slot_values):
        if slot_value == "缺失":  # 如果槽位值为缺失
            slot_name = list(scene["slots"][i].keys())[0]  # 获取槽位名称
            question = scene["slots"][i][slot_name]  # 获取对应反问句
            return question

    return "无匹配"


def update_scene(last_scene: str, current_scene: str) -> str:
    """
    更新当前场景的词槽值。

    Args:
        last_scene (str): 上一个场景，格式为 场景-词槽1-词槽2-...。
        current_scene (str): 当前场景，格式为 场景-词槽1-词槽2-...。

    Returns:
        str: 更新后的当前场景。
    """
    # 分割场景和词槽
    last_scene_parts = last_scene.split("-")
    current_scene_parts = current_scene.split("-")

    # 判断场景是否匹配
    if last_scene_parts[0] != current_scene_parts[0]:
        return current_scene  # 场景不匹配，直接返回当前场景

    # 场景匹配，更新词槽
    for i in range(1, len(current_scene_parts)):
        if current_scene_parts[i] == "缺失":
            current_scene_parts[i] = last_scene_parts[i]  # 更新为上一个场景的词槽值

    # 返回更新后的当前场景
    return "-".join(current_scene_parts)
