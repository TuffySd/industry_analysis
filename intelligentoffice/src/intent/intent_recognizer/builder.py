from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .models import (
    IntentNode,
    IntentRelation,
    IntentTree,
    SwitchEvent,
    SwitchSignal,
    SwitchType,
    TreeNode,
    UserContext,
)


@dataclass
class IntentTreeBuilder:
    """意图树构建器

    将LLM输出的意图节点列表 + 切换信号 + 用户上下文
    构建为可用于路由、决策和审计的多层意图树。
    """

    def build(
        self,
        nodes: List[IntentNode],
        switch_signal: Optional[SwitchSignal],
        user_ctx: UserContext,
        prev_tree: Optional[IntentTree] = None,
    ) -> IntentTree:
        """根据当前意图节点和切换信号，构建新的意图树。

        Args:
            nodes: 本轮识别出的意图节点列表（按时间/重要性排序）
            switch_signal: 可选的切换信号，由上游大模型COT输出
            user_ctx: 当前用户上下文（风险等级、标签等）
            prev_tree: 上一轮意图树，用于复用active_path等
        """

        tree = IntentTree()
        root = TreeNode("ROOT", "FINANCIAL_GOAL")
        tree.set_root(root)

        # 若存在历史树，复用 active_path
        if prev_tree and prev_tree.active_path:
            tree.set_active_path(list(prev_tree.active_path))

        for i, node in enumerate(nodes):
            tree_node = TreeNode(
                id=node.id,
                type=node.type,
                slots=node.slots,
                confidence=node.confidence,
                relation=node.relation,
            )

            # 处理切换信号
            if switch_signal is not None and switch_signal.node_index == i:
                self._handle_switch(tree, tree_node, switch_signal, prev_tree, user_ctx)
                continue

            # 按关系插入
            if node.relation == IntentRelation.SEQUENTIAL:
                root.children.append(tree_node)
            elif node.relation in (IntentRelation.OVERRIDE, IntentRelation.ABANDON):
                root.children.clear()
                root.children.append(tree_node)
            elif node.relation == IntentRelation.CONTRAST:
                contrast_branch = TreeNode("CONTRAST_BRANCH", "CONTRAST")
                contrast_branch.children.append(tree_node)
                root.children.append(contrast_branch)
            else:
                root.children.append(tree_node)

            # 展开复合意图
            if node.is_composite:
                sub_nodes = self._decompose_composite(node, user_ctx)
                tree_node.children.extend(sub_nodes)

        # 设置默认活跃路径（默认第一个分支）
        if not tree.active_path and root.children:
            first_child = root.children[0]
            tree.set_active_path([root, first_child])

        # 注入元数据
        tree.metadata.user_context = user_ctx
        return tree

    # ---- 内部方法 ----

    def _handle_switch(
        self,
        tree: IntentTree,
        new_node: TreeNode,
        signal: SwitchSignal,
        prev_tree: Optional[IntentTree],
        user_ctx: UserContext,
    ) -> None:
        """处理意图切换逻辑。

        支持 ABANDON / OVERRIDE / CONTRAST 等多种切换类型，
        并记录切换事件到元数据中。
        """

        tree.active_path.clear()

        if signal.type in (SwitchType.ABANDON, SwitchType.OVERRIDE):
            if tree.root is None:
                return

            tree.root.children.clear()
            tree.root.children.append(new_node)
            tree.active_path.extend([tree.root, new_node])

            # 记录切换事件
            event = SwitchEvent(
                from_node_id=signal.from_node_id,
                to_node_id=new_node.id,
                trigger=signal.trigger,
                risk_level=user_ctx.risk_level,
            )
            tree.metadata.switch_events.append(event)

        elif signal.type == SwitchType.CONTRAST:
            # 对比场景：保留原有分支，新增对比分支
            if tree.root is None:
                return

            contrast_branch = TreeNode("CONTRAST_SWITCH", "CONTRAST")
            contrast_branch.children.append(new_node)
            tree.root.children.append(contrast_branch)
            tree.active_path.extend([tree.root, contrast_branch, new_node])

            event = SwitchEvent(
                from_node_id=signal.from_node_id,
                to_node_id=new_node.id,
                trigger=signal.trigger,
                risk_level=user_ctx.risk_level,
            )
            tree.metadata.switch_events.append(event)

    def _decompose_composite(self, node: IntentNode, ctx: UserContext) -> List[TreeNode]:
        """展开复合意图为多步子意图。

        例如：
        - TRANSFER → VERIFY_RECIPIENT + CONFIRM_AMOUNT
        - STOCK_ANALYSIS → GET_PRICE_TREND + ANALYZE_FUNDAMENTALS
        """

        subs: List[TreeNode] = []
        node_type = node.type.upper()

        if node_type == "TRANSFER":
            subs.append(
                TreeNode(
                    "VERIFY_RECIPIENT",
                    "VERIFY_RECIPIENT",
                    slots={"recipient": node.slots.get("recipient")},
                )
            )
            subs.append(
                TreeNode(
                    "CONFIRM_AMOUNT",
                    "CONFIRM_AMOUNT",
                    slots={"amount": node.slots.get("amount")},
                )
            )

        elif node_type == "STOCK_ANALYSIS":
            subs.append(
                TreeNode(
                    "GET_PRICE_TREND",
                    "GET_PRICE_TREND",
                    slots={"stock": node.slots.get("stock")},
                )
            )
            subs.append(
                TreeNode(
                    "ANALYZE_FUNDAMENTALS",
                    "ANALYZE_FUNDAMENTALS",
                    slots={"stock": node.slots.get("stock")},
                )
            )

        # 可以根据需要继续扩展更多复合意图

        return subs
