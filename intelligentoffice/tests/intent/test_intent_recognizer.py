"""
Tests for intent_recognizer module.

This module tests the core functionality of:
- models.py: Data models for intent recognition
- taxonomy.py: Intent taxonomy definitions
- builder.py: Intent tree building
- classifier.py: Intent classification
"""

import pytest
import json
import os
import sys

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))

from intent.intent_recognizer.models import (
    IntentRelation,
    SwitchType,
    UserContext,
    IntentNode,
    TreeNode,
    SwitchSignal,
    SwitchEvent,
    IntentMetadata,
    IntentTree,
)
from intent.intent_recognizer.taxonomy import (
    IntentDefinition,
    IntentTaxonomy,
    build_default_taxonomy,
    DEFAULT_TAXONOMY,
)
from intent.intent_recognizer.builder import IntentTreeBuilder


# ═══════════════════════════════════════════════════════════════════════════════
# Model Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestIntentRelation:
    """Tests for IntentRelation enum"""

    def test_enum_values(self):
        """Test that all expected enum values exist"""
        assert IntentRelation.SEQUENTIAL.value == "SEQUENTIAL"
        assert IntentRelation.OVERRIDE.value == "OVERRIDE"
        assert IntentRelation.ABANDON.value == "ABANDON"
        assert IntentRelation.CONTRAST.value == "CONTRAST"
        assert IntentRelation.PARALLEL.value == "PARALLEL"


class TestSwitchType:
    """Tests for SwitchType enum"""

    def test_enum_values(self):
        """Test that all expected enum values exist"""
        assert SwitchType.ABANDON.value == "ABANDON"
        assert SwitchType.OVERRIDE.value == "OVERRIDE"
        assert SwitchType.CONTRAST.value == "CONTRAST"


class TestUserContext:
    """Tests for UserContext dataclass"""

    def test_basic_creation(self):
        """Test creating UserContext with minimal fields"""
        ctx = UserContext(user_id="user_123")
        assert ctx.user_id == "user_123"
        assert ctx.risk_level is None
        assert ctx.profile_tags == {}
        assert ctx.session_id is None

    def test_full_creation(self):
        """Test creating UserContext with all fields"""
        ctx = UserContext(
            user_id="user_456",
            risk_level="high",
            profile_tags={"vip": True, "age": 30},
            session_id="session_789"
        )
        assert ctx.user_id == "user_456"
        assert ctx.risk_level == "high"
        assert ctx.profile_tags == {"vip": True, "age": 30}
        assert ctx.session_id == "session_789"


class TestIntentNode:
    """Tests for IntentNode dataclass"""

    def test_basic_creation(self):
        """Test creating IntentNode with minimal fields"""
        node = IntentNode(id="test_1", type="QUERY")
        assert node.id == "test_1"
        assert node.type == "QUERY"
        assert node.slots == {}
        assert node.confidence == 1.0
        assert node.relation == IntentRelation.SEQUENTIAL
        assert node.is_composite is False

    def test_full_creation(self):
        """Test creating IntentNode with all fields"""
        node = IntentNode(
            id="test_2",
            type="DIAGNOSIS.VALUATION",
            slots={"stock": "600519"},
            confidence=0.95,
            relation=IntentRelation.OVERRIDE,
            is_composite=True
        )
        assert node.id == "test_2"
        assert node.type == "DIAGNOSIS.VALUATION"
        assert node.slots == {"stock": "600519"}
        assert node.confidence == 0.95
        assert node.relation == IntentRelation.OVERRIDE
        assert node.is_composite is True


class TestTreeNode:
    """Tests for TreeNode dataclass"""

    def test_basic_creation(self):
        """Test creating TreeNode with minimal fields"""
        node = TreeNode(id="root", type="ROOT")
        assert node.id == "root"
        assert node.type == "ROOT"
        assert node.slots == {}
        assert node.children == []
        assert node.confidence == 1.0
        assert node.relation is None

    def test_with_children(self):
        """Test creating TreeNode with children"""
        child = TreeNode(id="child_1", type="CHILD")
        parent = TreeNode(
            id="parent",
            type="PARENT",
            children=[child],
            relation=IntentRelation.SEQUENTIAL
        )
        assert len(parent.children) == 1
        assert parent.children[0].id == "child_1"
        assert parent.relation == IntentRelation.SEQUENTIAL


class TestSwitchSignal:
    """Tests for SwitchSignal dataclass"""

    def test_basic_creation(self):
        """Test creating SwitchSignal"""
        signal = SwitchSignal(node_index=0, type=SwitchType.OVERRIDE)
        assert signal.node_index == 0
        assert signal.type == SwitchType.OVERRIDE
        assert signal.from_node_id is None
        assert signal.trigger is None

    def test_full_creation(self):
        """Test creating SwitchSignal with all fields"""
        signal = SwitchSignal(
            node_index=1,
            type=SwitchType.ABANDON,
            from_node_id="prev_node",
            trigger="USER_INTERRUPT"
        )
        assert signal.node_index == 1
        assert signal.type == SwitchType.ABANDON
        assert signal.from_node_id == "prev_node"
        assert signal.trigger == "USER_INTERRUPT"


class TestSwitchEvent:
    """Tests for SwitchEvent dataclass"""

    def test_creation(self):
        """Test creating SwitchEvent"""
        event = SwitchEvent(
            from_node_id="node_a",
            to_node_id="node_b",
            trigger="risk_mismatch",
            risk_level="high"
        )
        assert event.from_node_id == "node_a"
        assert event.to_node_id == "node_b"
        assert event.trigger == "risk_mismatch"
        assert event.risk_level == "high"


class TestIntentMetadata:
    """Tests for IntentMetadata dataclass"""

    def test_default_creation(self):
        """Test creating IntentMetadata with defaults"""
        meta = IntentMetadata()
        assert meta.user_context is None
        assert meta.switch_events == []
        assert meta.raw_model_output is None

    def test_with_events(self):
        """Test creating IntentMetadata with switch events"""
        event = SwitchEvent(
            from_node_id="a",
            to_node_id="b",
            trigger="test",
            risk_level=None
        )
        meta = IntentMetadata(switch_events=[event])
        assert len(meta.switch_events) == 1


class TestIntentTree:
    """Tests for IntentTree dataclass"""

    def test_default_creation(self):
        """Test creating IntentTree with defaults"""
        tree = IntentTree()
        assert tree.root is None
        assert tree.active_path == []
        assert isinstance(tree.metadata, IntentMetadata)

    def test_set_root(self):
        """Test setting root node"""
        tree = IntentTree()
        root = TreeNode(id="root", type="ROOT")
        tree.set_root(root)
        assert tree.root == root

    def test_set_active_path(self):
        """Test setting active path"""
        tree = IntentTree()
        node1 = TreeNode(id="n1", type="A")
        node2 = TreeNode(id="n2", type="B")
        tree.set_active_path([node1, node2])
        assert len(tree.active_path) == 2

    def test_get_active_leaf(self):
        """Test getting active leaf node"""
        tree = IntentTree()
        node1 = TreeNode(id="n1", type="A")
        node2 = TreeNode(id="n2", type="B")
        tree.set_active_path([node1, node2])
        leaf = tree.get_active_leaf()
        assert leaf == node2

    def test_get_active_leaf_empty(self):
        """Test getting active leaf when path is empty"""
        tree = IntentTree()
        assert tree.get_active_leaf() is None


# ═══════════════════════════════════════════════════════════════════════════════
# Taxonomy Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestIntentDefinition:
    """Tests for IntentDefinition dataclass"""

    def test_basic_creation(self):
        """Test creating IntentDefinition"""
        intent = IntentDefinition(
            id="TEST_001",
            type="TEST.INTENT",
            name="Test Intent",
            level=2
        )
        assert intent.id == "TEST_001"
        assert intent.type == "TEST.INTENT"
        assert intent.name == "Test Intent"
        assert intent.level == 2
        assert intent.parent_id is None


class TestIntentTaxonomy:
    """Tests for IntentTaxonomy class"""

    def test_from_dict(self):
        """Test creating taxonomy from dict"""
        data = {
            "intents": [
                {"id": "ROOT", "type": "ROOT", "name": "Root", "level": 1},
                {"id": "CHILD", "type": "CHILD", "name": "Child", "level": 2, "parent_id": "ROOT"},
            ]
        }
        taxonomy = IntentTaxonomy.from_dict(data)
        assert "ROOT" in taxonomy._intents_by_id
        assert "CHILD" in taxonomy._intents_by_id

    def test_get_by_id(self):
        """Test getting intent by ID"""
        data = {
            "intents": [
                {"id": "TEST", "type": "TEST.TYPE", "name": "Test", "level": 1},
            ]
        }
        taxonomy = IntentTaxonomy.from_dict(data)
        intent = taxonomy.get_by_id("TEST")
        assert intent is not None
        assert intent.name == "Test"

    def test_get_by_id_not_found(self):
        """Test getting non-existent intent by ID"""
        data = {"intents": []}
        taxonomy = IntentTaxonomy.from_dict(data)
        assert taxonomy.get_by_id("NONEXISTENT") is None

    def test_get_by_type(self):
        """Test getting intent by type"""
        data = {
            "intents": [
                {"id": "TEST", "type": "TEST.TYPE", "name": "Test", "level": 1},
            ]
        }
        taxonomy = IntentTaxonomy.from_dict(data)
        intent = taxonomy.get_by_type("TEST.TYPE")
        assert intent is not None
        assert intent.name == "Test"

    def test_children_of(self):
        """Test getting children of an intent"""
        data = {
            "intents": [
                {"id": "PARENT", "type": "PARENT", "name": "Parent", "level": 1},
                {"id": "CHILD1", "type": "CHILD1", "name": "Child 1", "level": 2, "parent_id": "PARENT"},
                {"id": "CHILD2", "type": "CHILD2", "name": "Child 2", "level": 2, "parent_id": "PARENT"},
            ]
        }
        taxonomy = IntentTaxonomy.from_dict(data)
        children = taxonomy.children_of("PARENT")
        assert len(children) == 2

    def test_as_tree(self):
        """Test exporting taxonomy as tree structure"""
        data = {
            "intents": [
                {"id": "ROOT", "type": "ROOT", "name": "Root", "level": 1},
            ]
        }
        taxonomy = IntentTaxonomy.from_dict(data)
        tree = taxonomy.as_tree()
        assert "roots" in tree
        assert len(tree["roots"]) == 1


class TestDefaultTaxonomy:
    """Tests for default taxonomy"""

    def test_default_taxonomy_exists(self):
        """Test that default taxonomy is created"""
        assert DEFAULT_TAXONOMY is not None
        assert len(DEFAULT_TAXONOMY._intents_by_id) > 0

    def test_build_default_taxonomy(self):
        """Test building default taxonomy"""
        taxonomy = build_default_taxonomy()
        assert taxonomy is not None
        assert taxonomy.get_by_type("CHAT") is not None
        assert taxonomy.get_by_type("KNOWLEDGE_QA") is not None
        assert taxonomy.get_by_type("INDEX_QA") is not None

    def test_chat_intent_exists(self):
        """Test that CHAT intent is defined"""
        chat = DEFAULT_TAXONOMY.get_by_type("CHAT")
        assert chat is not None
        assert chat.name == "闲聊"

    def test_knowledge_qa_intent_exists(self):
        """Test that KNOWLEDGE_QA intent is defined"""
        knowledge = DEFAULT_TAXONOMY.get_by_type("KNOWLEDGE_QA")
        assert knowledge is not None
        assert knowledge.name == "知识问答"

    def test_index_qa_intent_exists(self):
        """Test that INDEX_QA intent is defined"""
        index = DEFAULT_TAXONOMY.get_by_type("INDEX_QA")
        assert index is not None
        assert index.name == "指标问答"


# ═══════════════════════════════════════════════════════════════════════════════
# Builder Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestIntentTreeBuilder:
    """Tests for IntentTreeBuilder"""

    def test_basic_build(self):
        """Test building a basic intent tree"""
        builder = IntentTreeBuilder()
        user_ctx = UserContext(user_id="test_user")
        
        nodes = [
            IntentNode(id="intent_1", type="QUERY.MARKET", confidence=0.9)
        ]
        
        tree = builder.build(nodes=nodes, switch_signal=None, user_ctx=user_ctx)
        
        assert tree.root is not None
        assert len(tree.active_path) == 2  # root + first child

    def test_build_with_switch_signal(self):
        """Test building tree with switch signal"""
        builder = IntentTreeBuilder()
        user_ctx = UserContext(user_id="test_user")
        
        nodes = [
            IntentNode(id="intent_1", type="QUERY.MARKET"),
            IntentNode(id="intent_2", type="DIAGNOSIS.VALUATION"),
        ]
        
        switch = SwitchSignal(
            node_index=1,
            type=SwitchType.OVERRIDE,
            from_node_id="intent_1",
            trigger="USER_REQUEST"
        )
        
        tree = builder.build(nodes=nodes, switch_signal=switch, user_ctx=user_ctx)
        
        assert tree.root is not None
        assert len(tree.metadata.switch_events) == 1

    def test_build_with_previous_tree(self):
        """Test building tree with previous tree state"""
        builder = IntentTreeBuilder()
        user_ctx = UserContext(user_id="test_user")
        
        # First build
        nodes1 = [IntentNode(id="intent_1", type="QUERY.MARKET")]
        prev_tree = builder.build(nodes=nodes1, switch_signal=None, user_ctx=user_ctx)
        
        # Second build with previous tree
        nodes2 = [IntentNode(id="intent_2", type="DIAGNOSIS.VALUATION")]
        tree = builder.build(nodes=nodes2, switch_signal=None, user_ctx=user_ctx, prev_tree=prev_tree)
        
        assert tree.root is not None


# ═══════════════════════════════════════════════════════════════════════════════
# Integration Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestIntentRecognitionIntegration:
    """Integration tests for the full intent recognition flow"""

    def test_full_flow_simple(self):
        """Test a simple end-to-end intent recognition flow"""
        user_ctx = UserContext(user_id="user_123", session_id="session_456")
        
        nodes = [
            IntentNode(
                id="intent_index_qa",
                type="INDEX_QA",
                slots={"stock": "600519", "stock_name": "贵州茅台"},
                confidence=0.92
            )
        ]
        
        builder = IntentTreeBuilder()
        tree = builder.build(nodes=nodes, switch_signal=None, user_ctx=user_ctx)
        
        assert tree.root is not None
        assert tree.root.type == "FINANCIAL_GOAL"
        assert len(tree.root.children) == 1
        assert tree.root.children[0].type == "INDEX_QA"
        
        assert tree.metadata.user_context == user_ctx

    def test_full_flow_chat(self):
        """Test intent recognition flow for chat"""
        user_ctx = UserContext(user_id="user_123")
        
        nodes = [IntentNode(id="intent_chat", type="CHAT")]
        builder = IntentTreeBuilder()
        tree = builder.build(nodes=nodes, switch_signal=None, user_ctx=user_ctx)
        
        assert tree.root is not None
        assert tree.root.children[0].type == "CHAT"

    def test_full_flow_knowledge_qa(self):
        """Test intent recognition flow for knowledge QA"""
        user_ctx = UserContext(user_id="user_123")
        
        nodes = [IntentNode(id="intent_knowledge", type="KNOWLEDGE_QA")]
        builder = IntentTreeBuilder()
        tree = builder.build(nodes=nodes, switch_signal=None, user_ctx=user_ctx)
        
        assert tree.root is not None
        assert tree.root.children[0].type == "KNOWLEDGE_QA"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
