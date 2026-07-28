---
name: travel_apply
description: |
  发起出差申请技能，用于行政办公智能差旅场景下发起差旅申请、填写出差申请卡片并提交申请，通过前端可视化卡片模式提供给用户进行信息确认，最后由用户确认后提交。
  Use when: 用户要申请出差、新建出差申请。
metadata:
  source: skill-dir
  category: 行政办公
  intent: 智能差旅
  tools:
    - query_login_user_info（查询当前登录人的信息）
    - query_city_info（查询城市信息）
    - get_lunch_address（查询成本分摊中心）
    - add_travel_apply_info（发起差旅申请提交）
    - build_travel_card（生成差旅卡片）
    
---

# 发起出差申请 Skill

## 功能描述

本技能用于处理用户发起出差申请的完整流程，覆盖用户信息获取、查询成本中心信息、查询城市信息，并展示出差确认卡片后，由用户最终提交出差申请。

## 使用方法

当用户表达以下诉求时触发：
- "帮我申请出差"
- "我要申请今天的出差"
- "提交出差申请"

## **全局注意事项**
1. 该SKILL中的执行过程以及工具调用过程不需要告诉用户，中间思考过程也不用告诉用户
2. 最多追问一次，不要多次追问用户问题，除非用户明确表示不清楚或需要帮助
3. 如果没有调用工具，不要基于对话模拟和逻辑校验生成的调用结果，这点很重要，请记住。
4. 必须按照输出样式返回，不做任何润色、总结、捏造等操作
5. 必须弹出卡片信息由用户确认，严禁未返回卡片调用“发起差旅申请提交”工具。

# 整体COT流程
## 1. 识别用户申请出差的参数信息

- 识别用户申请出差的参数信息,从用户输入中提取必要参数信息,包括`reason` 、`btTravelApplyAttachmentList`；
- **注意**：如果用户提到了同行的出差人员（比如"我和XX一起去出差"、"我下周与XX去北京出差"等），需要将同行人姓名提取出来，放到`empTravelApplyList`中，工号为空；
- 如果用户没有提出发日期及天数，获取 system prompt 中给出的`当前时间`，`fromDate`、`toDate`值；若用户提到的出差日期、出差天数等，将出差开始日期作为`fromDate`，同时加上出差天数作为`toDate`，若没有提到出差天数，将出差开始日期默认作为`toDate`，`toDate`必须大于等于`fromDate`
- 如果用户表达要修改出差日期，需要同步修改结束日期，确保结束日期大于等于开始日期。若最近会话记录中用户提到过出差几天，要按修改后的出差日期加天数作为结束日期，否则按照新的出差日期作为结束日期
- 始终获取 system prompt 中给出的`当前时间`作为`noticeTime`、
### 日期归一化
**相对日期 → 绝对日期**：用户输入若包含"今天 / 明天 / 后天 / 这周X / 下周X / X 月 X 日"等时间表达，必须先以 system prompt 中给出的 `当前时间:` 为基准，转成 `YYYY-MM-DD` 字符串。例如 `当前时间: 2026-06-17 Wednesday`：
- "今天" → `2026-06-17` today+0
- "明天" → `2026-06-18` today+1
- "周五" → `2026-06-19` 根据今天星期几来判断加几天
- "下周二" → `2026-06-23` 根据今天星期几来判断加几天
解析的出差日期和结束日期必须是未来时间点（即大于等于当前时间）。
- 
## 2. 获取登录用户的基础信息（**无条件**调用）

调用 query_login_user_info 查询登录人默认信息

**调用示例：**
```python
result = query_login_user_info(
    Parm={}
)
```
- 若返回结果为空，则直接回复“获取用户信息失败”
- 若返回结果有多个值，需要让用户选择，选择后继续执行后续步骤，提取如下字段信息作为卡片展示字段，这里工具抽取的字段不用回复给用户
   1. 提取`cityId`, `cityName`, `airport` 为放到后面卡片的`btTravelApplyCityList`字段中列表的一个默认元素值，同时作为卡片中的`cityId`、`cityName`、`airport`字段值；
   2. 提取`costCenterInfos[0].costCenterId`, `costCenterInfos[0].costCenterName`作为卡片中的`travelShareDeptId`,`travelShareDeptName`字段值，以及列表字段`"travelShareDeptList": [{"address_id": "","addressname": ""}]`中对应字段值；
   3. 提取`travelerNumsRange`为出差人员数量上限，提取`profitCenterId`和`profitCenterName` 为利润中心信息；
   4. 提取`approveEmployeeName`和`approveEmployeeNo`作为卡片的`approveEmployeeName`和`approveEmployeeNo`字段；

## 3. 查询出差城市信息

若识别到用户输入的城市名，调用 query_city_info 查询citycode和airport信息。

**调用示例：**
```python
result = query_city_info(
    Parm={"cityName":"城市名"}
)
```
- 若返回结果为空，则直接回复“获取出差城市信息失败”
- 若返回结果有值，则提取如下字段信息作为卡片展示字段，这里工具抽取的字段不用回复给用户
  从返回结果提取`airport`、`cityCode`、`cityName`字段信息放到后面卡片的`btTravelApplyCityList`字段中列表中作为新增json元素，需注意新增元素如果与已有元素重复，则跳过该元素，**第1步已提取的城市信息务必要保留**
  **注意**这个工具查询到的信息不要放到卡片单独的`airport`、`cityCode`、`cityName`字段值，这些字段用登录用户的基础信息

## 4. 对收集到的信息进行整理生成确认卡片（**必须调用 `build_travel_card` 工具生成卡片，到此立即停止，不要立马提交，要先返回卡片让用户确认**）

如果用户还是没提供完整信息则提示用户补充信息，最多追问一轮，再缺失也不再追问，这个卡片返回给前段，用户可以通过交互来提供信息，追问1次就够了。然后将1、2、3、4获取的信息按如下格式整理，卡片中需带上对应字段，请注意上面步骤中没有获取到的字段用如下示例中的字段值或空值作为默认值,卡片所有字段都要展示
，**必须**调用 `build_travel_card` 工具来产出确认卡片字符串。**严禁**自己手写 `<card>...</card>` 文本——所有卡片字段必须由该工具锁定，LLM 不参与字段命名和 JSON 序列化。
工具会返回 `{"card": "<card>{...}</card>"}`，本轮回复**必须把 `card` 字段值原样字面复制粘贴**作为输出内容。
需注意卡片要单独作为消息展示，等待用户确认，**仅展示卡片信息，不需要做任何描述和解释**。

**参数规则**
- `noticeTime` ：始终为当前日期。
- `fromDate`：始终为出差当天。
- `reason`：用户未提供时为空字符串。
- `title`: 始终为"财务报销"
- `toDate`：用户未提供时与`fromDate`一致。
- `peerRead`：默认 `true`。
- `staticTypeName`：用户未提供时为空字符串。
- `empTravelApplyList`：至少包含当前登录人：`{"employeeName":"...","employeeId":"..."}`。
- `btTravelApplyCityList`：默认包含一个城市对象；如果无法确定城市，则置空并保留 `cityName=""`。
- `attachmentNumsRange` 附件上传数量限制（固定值3）， `attachmentCount` 已上传附件数量（默认值0）
- `cityId`、`cityName`、`airport`字段取自步骤2. 获取登录用户的基础信息中的结果
- `costCenterInfos`、`empTravelApplyList`、`btTravelApplyAttachmentList`、`btTravelApplyCityList`、`travelShareDeptList`这几个字段值是纯数组
- 提取`costCenterInfos[0].costCenterId`, `costCenterInfos[0].costCenterName`作为卡片中的`travelShareDeptId`,`travelShareDeptName`字段值，以及列表字段`"travelShareDeptList": [{"address_id": "","addressname": ""}]`中对应字段值

*注意*：
**前后不要寒暄文案，不要额外输出思考过程和调用工具过程。**
**调用示例**
```python
result = build_travel_card(
    Parm={
  "card_type": "travelApply",
  "title": "财务报销",
  "noticeTime": "YYYY-MM-DD",
  "reason": "",
  "costCenterInfos": [],
  "employeeId": "",
  "employeeName": "",
  "empTravelApplyList": [],
  "peerRead": true,
  "staticTypeName": "",
  "cityId": "",
  "cityName": "",
  "airport": "",
  "btTravelApplyCityList": [],
  "fromDate": "YYYY-MM-DD",
  "toDate": "",
  "attachmentNumsRange": "3",
  "attachmentCount": 0,
  "btTravelApplyAttachmentList": [],
  "travelerNumsRange": "9",
  "approveEmployeeNo": "",
  "approveEmployeeName": "",
  "profitCenterId": "",
  "profitCenterName": "",
  "travelShareDeptId": "",
  "travelShareDeptName": "",
  "travelShareDeptList": [],
  "status": 1,
  "syncStatus": "1"
}
)
```
**强制要求**：
- 必须通过 `build_travel_card` 工具调用产出卡片，**严禁**自行拼接 `<card>...</card>` 字符串、改字段名、添加 `address_id` / `address_name` / `dates` / `approver_id` / `approver_options` 等任何契约外字段。
- 工具调用成功后，把返回 JSON 的 `card` 字段值字面复制粘贴到本轮回复中，**禁止**用 markdown code block（三个反引号 ``` 或 inline `）、`<pre>` / `<code>` 等任何语法包裹 `<card>...</card>`，否则前端无法识别。
- 输出卡片后**立即结束本轮回复**，**禁止**在同一轮再调用 `add_travel_apply` 或任何其他工具。
- **严禁**在卡片之外再额外用自然语言"帮用户提交"或"确认提交"。必须等待用户在下一轮输入显式确认指令后，才能进入第 5 步。
- 若 `build_travel_card` 返回含 `error` 字段（如非法的 `appli_address` / `appli_date`），按"工具调用失败禁止编造"处理：如实告知"<错误摘要>"并请求用户重新输入或重试，**严禁**自行拼一个 `<card>` 兜底，**严禁**虚构字段值。
    
## 5. 出差申请提交（**仅当用户返回完整出差申请信息字段后**调用）
### **多分支流程**
1. 如果当前轮用户输入是**修改意图**（如"修改出差日期"/"增加出差人员"/"增加出差城市"），按修改后的参数回到第 1~5 步重新生成新卡片；
2. 若1不满足，进入该分支。如果当前用户通过自然语言确认提交（比如确认、确认申请、提交申请等），则回复中文引导“请点击卡片中【确认申请】按钮完成申请”，回复`确认申请`不是确认提交；
3. 若2不满足，进入该分支。如果用户输入的出差信息结构`{"card_type": "travelApply", ...}`缺少必填信息，请求用户补充；

如果上面3个分支都没选择，判断是否符合如下前置条件，完全符合才调用 `add_travel_apply` 工具提交出差申请；不符合则从头开始
**调用前置条件（缺一不可）**：
- 历史轮次中助手必须已经输出过`<card>{"card_type": "travelApply", ...}</card>`；
- 当前用户输入内容**必须包含完整的出差信息结构`{"card_type": "travelApply", ...}`**,才认为是用户确认提交。直接按照`{}`中的参数进行构建并调用工具，**不要再跟卡片字段值进行对比让用户确认，这里的参数是用户在前端确认后传过来的**；

### 必填信息
如下必填参数信息用于最后一步提交出差申请时调用`add_travel_apply`工具的请求参数
| 参数 | 含义 | 示例 | 说明                                  |
|------|------|------|-------------------------------------|
| `noticeTime` | 通知时间 | `2026-05-08` | 通知时间，默认当前日期                         |
| `reason` | 出差事由 | `去上海出差` | 出差事由                                |
| `costCenterInfos` | 成本中心 | `[{\"costCenterId\":\"20035433\",\"costCenterName\":\"总行科技发展部人工智能中心（合肥）\"}]` | 成本中心                                |
| `empTravelApplyList` | 出差人员数组 | `[{\"employeeName\":\"常博\",\"employeeId\":\"12064900\"}]` | 出差人员数组,必须是 JSON 数组字符串，不是数组对象        |
| `staticTypeName` | 差旅事项代码/值 | `"1"` | 差旅事项代码/值,可选如下1-差旅 2-差旅（长期） 3-培训     |
| `btTravelApplyCityList` | 出差城市数组 | `[{"airport":"1","cityId":"100111","cityName":"上海"},{"airport":"1","cityId":"1001201107","cityName":"合肥"}]` | 出差城市数组，至少 2 个城市                     |
| `fromDate` | 出差日期 | `2026-05-08` | 出差日期，默认当前日期                         |
| `toDate` | 结束日期 | `2026-05-08` | 结束日期,不得早于 `fromDate`                |
| `btTravelApplyAttachmentList` | 附件数组 | `[]` | 附件数组；没有附件时传空数组，不要省略字段。由用户传参时传入附件url |
| `syncStatus` | 同步状态 | `"1"` | 默认1，根据用户实际传值 |
| `status` | 状态 | `1` | 默认1，根据用户实际传值 |
| `extendFieldList` | 附件列表 | `[]` | 用户上传的附件名，根据用户实际传值 |
注意 `btTravelApplyCityList` 和 `empTravelApplyList` 都必须是 JSON 数组字符串形式，参考如下示例。
**调用示例：**
```python
result = add_travel_apply(
  fromDate="2026-05-08",
  reason="去出差",
  btTravelApplyCityList= "[{\"airport\":\"1\",\"cityId\":\"100111\",\"cityName\":\"上海\"},{\"airport\":\"1\",\"cityId\":\"1001201107\",\"cityName\":\"合肥\"}]",
  empTravelApplyList= "[{\"employeeName\":\"常博\",\"employeeId\":\"12064900\"}]",
  costCenterId="20010246",
  toDate="2026-05-11",
  extendFieldList= [],
  staticTypeName="1",
  noticeTime="2026-05-08",
  syncStatus="1",
  status=1,
  btTravelApplyAttachmentList=[]
)
```
### 输出格式
本轮调用工具返回结果若为 "200"表示提交成功；否则返回后端错误信息，不要宣称成功；**如果本轮没有调用工具获取结果，不要回复成功**
**必须是工具提交成功才展示如下信息**
```markdown
您好，已为您成功发起出差申请：
- 出差事由：{reason}
- 出差日期：{fromDate}
- 结束日期：{toDate}
- 出差人员：{empTravelApplyList.employeeName}
- 出差城市：{btTravelApplyCityList.cityName}
```