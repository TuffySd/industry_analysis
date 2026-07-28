from typing import Set, Dict, List
from .TRSRPC_pb2 import PermissionRPC

class TRSSchema:
    def __init__(self):
        self.name: str = None
        self.partnum: int = 0
        self.nodeList: Set[str] = None
        self.partmain: Dict[str, List[int]] = None
        self.partcopy: Dict[str, List[int]] = None
        self.readwrite: bool = False

    def getPartnum(self) -> int:
        """获取分区数"""
        return self.partnum

    def setPartnum(self, partnum: int):
        """设置分区数 > 0"""
        self.partnum = partnum

    def getNodeList(self) -> Set[str]:
        """获取节点集合"""
        return self.nodeList

    def setNodeList(self, nodeList: Set[str]):
        """设置节点列表"""
        self.nodeList = nodeList

    def addNode(self, node: str):
        """添加节点"""
        if self.nodeList is None:
            self.nodeList = set()
        self.nodeList.add(node)

    def removeNode(self, node: str) -> bool:
        """移除节点"""
        if self.nodeList is None:
            return False
        return self.nodeList.remove(node) if node in self.nodeList else False

    def isReadwrite(self) -> bool:
        """可读写"""
        return self.readwrite

    def getName(self) -> str:
        """获取模式名"""
        return self.name

    def clearPartition(self):
        """清理分区映射"""
        if self.partcopy is not None:
            self.partcopy.clear()
        if self.partmain is not None:
            self.partmain.clear()

    def getPartmain(self) -> Dict[str, List[int]]:
        """获取主分区映射"""
        return self.partmain

    def setPartmain(self, partmain: Dict[str, List[int]]):
        """设置主分区映射"""
        self.partmain = partmain

    def getPartcopy(self) -> Dict[str, List[int]]:
        """获取副分区映射"""
        return self.partcopy

    def setPartcopy(self, partcopy: Dict[str, List[int]]):
        """设置副分区映射"""
        self.partcopy = partcopy

    def print(self) -> str:
        """以String打印模式信息"""
        formatter = []
        formatter.append(f"{{name={self.name},")
        formatter.append(f"partnum={self.partnum},")
        formatter.append(f"readwrite={self.readwrite},")
        formatter.append(f"nodeList=[{';'.join(self.nodeList if self.nodeList else [])}],")
        formatter.append(f"partmain=[{';'.join(self.convertPartParamList(self.partmain))}],")
        formatter.append(f"partcopy=[{';'.join(self.convertPartParamList(self.partcopy))}]}}")
        return "\n".join(formatter)

    def writeTo(self) -> PermissionRPC.TRSSchemaRPC:
        """转换为RPC对象"""
        schemaBuilder = PermissionRPC.TRSSchemaRPC()
        schemaBuilder.name = self.name
        schemaBuilder.partnum = self.partnum
        for node in self.nodeList:
            schemaBuilder.nodelist.append(node)
        schemaBuilder.partmain.extend(self.convertPartParamList(self.partmain))
        schemaBuilder.partcopy.extend(self.convertPartParamList(self.partcopy))
        schemaBuilder.readwrite = self.readwrite
        return schemaBuilder

    @staticmethod
    def convertPartParamMap(container: Dict[str, List[int]], newline: str):
        """转换分区参数映射"""
        nodeStart = newline.index("[")
        nodeEnd = newline.index("]")
        key = newline[nodeStart + 1:nodeEnd]
        parts = newline[nodeEnd + 1:].split(",")
        partlist = []
        for part in parts:
            if part is None or part.strip() == "":
                continue
            value = int(part)
            partlist.append(value)
        container[key] = partlist

    @staticmethod
    def convertPartParamList(partMap: Dict[str, List[int]]) -> List[str]:
        """转换分区参数列表"""
        if partMap is None:
            return []
        ret = []
        sortList = sorted(partMap.keys())
        for node in sortList:
            line = []
            partList = sorted(partMap[node])
            line.append(f"[{node}]")
            parts = []
            for part in partList:
                parts.append(f"{part:03d}")
            line.append(",".join(parts))
            ret.append("".join(line))
        return ret

    @staticmethod
    def readFrom(schemaRpc: PermissionRPC.TRSSchemaRPC) -> 'TRSSchema':
        """从RPC对象读取"""
        schema = TRSSchema()
        schema.name = schemaRpc.name
        schema.partnum = schemaRpc.partnum
        schema.readwrite = schemaRpc.readwrite
        nodeList = set()
        schema.nodeList = nodeList
        for node in schemaRpc.nodelist:
            nodeList.add(node)
        partmain = {}
        schema.partmain = partmain
        for main in schemaRpc.partmain:
            TRSSchema.convertPartParamMap(partmain, main)
        partcopy = {}
        schema.partcopy = partcopy
        for copy in schemaRpc.partcopy:
            TRSSchema.convertPartParamMap(partcopy, copy)
        return schema
