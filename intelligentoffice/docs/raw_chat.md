# llm 流式数据拼接，解析
基于 ​ag_ui_event.py​ 自定义流数据事件CustomEvent，帮忙看优化backend/src/executor/graph_parser.py 完善解析下发CUSTOM绘图事件。

## 原数据格式
```sse 1
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.3003285, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "\n\n从分时资金"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.3305385, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "流向来看，"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.3754675, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "海伦哲今日资金"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.4742754, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "走势呈现明显的\""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.4770396, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "V 型"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.5105257, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "\"特征：早盘"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.6695986, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "至午后主力资金持续"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.6774707, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "净流出，"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.761828, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "最大净流出规模超过"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.764206, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": " 5 "}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.7679102, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "亿元；但收盘"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754577.8219888, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "前 30"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.200311, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": " 分钟出现显著"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.2027085, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "变化"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.6509898, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "，主力资金开始大幅"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.6915154, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "回流，最终实现"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.800602, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "小幅净流入。这种"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.937603, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "尾盘回流现象通常"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.9416695, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "有两种"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.9515903, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "解读：一是主力"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754578.9782794, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "在低位吸筹"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.04303, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "，二是主力做"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.1600266, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "盘修饰资金流向"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.1646044, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "数据"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.26383, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "。\n\n[!"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.2669487, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "graph: {\""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.3009233, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "pid\": 3"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.3023868, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": ", \"title\":"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.3739176, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": " \"主力资金表现\","}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.4056249, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": " \"type\": \""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.4468307, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "bar_graph\", \""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.4766712, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "parameters\": {\"code"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.4800277, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "\": \"SZ3"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.5462918, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "0020"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.555479, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "1\", \"type"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.6207407, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "\": \"stock\"}}"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.6554272, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "]\n\n**结论"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.6646397, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "**：资金面"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.7348788, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "**温和偏强"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.8116577, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "**（尾盘回流"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754579.8927565, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "显示有资金承接"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754580.022107, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "，但全天"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754580.0245557, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "净流出规模较大，"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754580.0280616, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "需观察"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773754580.0648038, "messageId": "5ee4538f-3a06-4d95-8001-eb56ad3c3a2e", "delta": "后续持续性）\n\n"}
...
```

```sse 2
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.172343, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "近期变化**："}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.199446, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "持股数量"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.2433705, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "增加 13"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.2470984, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "4"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.2798612, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "6.72"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.3473527, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": " 万股，占"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.352532, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "流通股比例提升 "}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.388334, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "1.34"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.4592583, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": " 个百分点\n\n["}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.4940798, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "!graph: {\""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.4969997, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "pid\": 4"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.6036844, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": ", \"title\":"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.6083086, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": " \"北上资金\","}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.6472218, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": " \"type\": \""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.6810834, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "line_graph\", \""}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.710705, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "parameters\": {\"code"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.777998, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "\": \"SZ3"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.7825532, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "0020"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.8183103, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "1\", \"type"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.8228447, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "\": \"stock\"}}"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.8804247, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "]\n\n北向资金"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.981354, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "持仓占比 1"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755957.984049, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": ".83"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.0821028, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "% 处于**"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.0851216, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "温和"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.0875788, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "配置区间**，"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.2016854, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "既非高度集中"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.251293, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "也非完全忽视"}
data: {"type": "TEXT_MESSAGE_CONTENT", "timestamp": 1773755958.2900255, "messageId": "63259f91-910f-43f0-b425-94a88fb42197", "delta": "。近期"}
```

## 解析数据方案：

‵‵‵

1. 使程序能从LLM流式输出中检测[!graph: {...}]标记和提取图表数据，如{"pid": 3, "title": "主力资金表现", "type": "bar_graph", "parameters": {}}

2. 在backend/src/gateway/routes/messages.py 代码中通过不同 EVENT 下发。 

3. 保证图片结构资源使用CustomEvent.custom_graph单独下发；文本使用AgUiEvent.text_message_content下发，发送前注意不包括整个数据[!graph: {...}]标记

4. 最后进行测试。

```

## 期望的格式：

```
data: {"type": "CUSTOM", "timestamp": 1773648491.1277568, "name": "graph", "value": {"messageId": "183d4ead-4fa9-4f2f-b01a-8bcf85cddc50", "graphId": 3, "graphTitle": "主力资金表现", "graphType": "bar_graph", "parameters": {"code": "SH600004"}}}
```

