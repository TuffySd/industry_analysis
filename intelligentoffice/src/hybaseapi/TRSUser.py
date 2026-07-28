from enum import Enum
from typing import List, Set
from .TRSRPC_pb2 import PermissionRPC

class APIPermission(Enum):
    """API权限枚举"""
    none = 0        # 无权限
    search = 1      # 搜索权限
    insert = 4      # 入库权限
    createdb = 8    # 建库权限
    deletedb = 16   # 删库权限
    hadoop = 32     # 访问hadoop权限
    all = 2         # 全部权限

class CONSOLEPermission(Enum):
    """控制台权限枚举"""
    none = 0        # 无权限
    readonly = 1    # 只读权限
    all = 2         # 全部权限
    
    @staticmethod
    def valueOf(i: int):
        if i == 0:
            return CONSOLEPermission.none
        elif i == 1:
            return CONSOLEPermission.readonly
        elif i == 2:
            return CONSOLEPermission.all
        return CONSOLEPermission.none

class TRSUser:
    def __init__(self):
        self.name: str = None                    # 用户名
        self.schemas: Set[str] = set()           # 模式集合
        self.defSchema: str = None               # 默认模式
        self.createDate: int = 0                 # 创建时间
        self.updateDate: int = 0                 # 更新时间
        self.comment: str = None                 # 备注
        self.enable: bool = False                # 是否启用
        self.consolePermission: int = 0          # 管理台权限
        self.apiPermission: int = 0              # API权限
        self.ipWhiteList: List[str] = []         # IP白名单
        self.ipBlackList: List[str] = []         # IP黑名单
        self.ownerType: int = 1                  # 所有者类型

    # 基本的getter/setter方法
    def getName(self) -> str:
        return self.name

    def setName(self, name: str):
        self.name = name

    def getSchemas(self) -> Set[str]:
        return self.schemas

    def SetSchemas(self, schemas: Set[str]):
        self.schemas = schemas

    def addSchemas(self, schemas):
        if isinstance(schemas, set):
            if self.schemas is None:
                self.schemas = schemas
            else:
                self.schemas.update(schemas)
        elif isinstance(schemas, list):
            for schema in schemas:
                self.addSchema(schema)

    def addSchema(self, schema: str):
        if self.schemas is None:
            self.schemas = set()
        self.schemas.add(schema)

    def removeSchema(self, schema: str) -> bool:
        if self.schemas is None or schema is None:
            return False
        removed = False
        if schema in self.schemas:
            self.schemas.remove(schema)
            removed = True
            if schema == self.defSchema:
                if len(self.schemas) == 0:
                    self.setDefSchema(None)
                else:
                    self.setDefSchema(next(iter(self.schemas)))
        return removed

    def getDefSchema(self) -> str:
        return self.defSchema

    def setDefSchema(self, defSchema: str):
        self.defSchema = defSchema

    def getCreateDate(self) -> int:
        return self.createDate

    def setCreateDate(self, createDate: int):
        self.createDate = createDate

    def getUpdateDate(self) -> int:
        return self.updateDate

    def setUpdateDate(self, updateDate: int):
        self.updateDate = updateDate

    def getComment(self) -> str:
        return self.comment

    def setComment(self, comment: str):
        self.comment = comment

    def isEnable(self) -> bool:
        return self.enable

    def setEnable(self, enable: bool):
        self.enable = enable

    def getConsolePermission(self) -> CONSOLEPermission:
        return CONSOLEPermission.valueOf(self.consolePermission)

    def setConsolePermission(self, consolePermission: CONSOLEPermission):
        self.consolePermission = consolePermission.value

    # API权限相关方法
    def searchAble(self) -> bool:
        return self.apiUnlimitAble() or (self.apiPermission & APIPermission.search.value) == APIPermission.search.value

    def createdbAble(self) -> bool:
        return self.apiUnlimitAble() or (self.apiPermission & APIPermission.createdb.value) == APIPermission.createdb.value

    def deletedbAble(self) -> bool:
        return self.apiUnlimitAble() or (self.apiPermission & APIPermission.deletedb.value) == APIPermission.deletedb.value

    def hadoopAble(self) -> bool:
        return self.apiUnlimitAble() or (self.apiPermission & APIPermission.hadoop.value) == APIPermission.hadoop.value

    def insertAble(self) -> bool:
        return self.apiUnlimitAble() or (self.apiPermission & APIPermission.insert.value) == APIPermission.insert.value

    def apiUnlimitAble(self) -> bool:
        return self.apiPermission == APIPermission.all.value

    def getApiPermission(self) -> List[APIPermission]:
        if self.apiPermission == APIPermission.none.value:
            return [APIPermission.none]
        if self.apiPermission == APIPermission.all.value:
            return [APIPermission.all]
        partPermission = []
        if self.searchAble():
            partPermission.append(APIPermission.search)
        if self.createdbAble():
            partPermission.append(APIPermission.createdb)
        if self.deletedbAble():
            partPermission.append(APIPermission.deletedb)
        if self.insertAble():
            partPermission.append(APIPermission.insert)
        if self.hadoopAble():
            partPermission.append(APIPermission.hadoop)
        return partPermission if partPermission else None

    def addApiPermission(self, apiPermission: APIPermission):
        if apiPermission in [APIPermission.deletedb, APIPermission.hadoop, APIPermission.insert, 
                           APIPermission.createdb, APIPermission.search]:
            if (self.apiPermission & APIPermission.all.value) == APIPermission.all.value:
                self.apiPermission = self.apiPermission - APIPermission.all.value
            self.apiPermission = self.apiPermission | apiPermission.value
        elif apiPermission == APIPermission.all:
            self.apiPermission = apiPermission.value
        else:  # none or default
            self.apiPermission = 0

    def getApiAllPermission(self) -> int:
        return (APIPermission.search.value + APIPermission.insert.value + 
                APIPermission.createdb.value + APIPermission.deletedb.value + 
                APIPermission.hadoop.value)

    def removeApiPermission(self, apiPermission: APIPermission):
        tmpApiPermission = self.apiPermission
        if self.apiUnlimitAble():
            tmpApiPermission = self.getApiAllPermission()
            
        if apiPermission == APIPermission.deletedb and self.deletedbAble():
            self.apiPermission = tmpApiPermission - apiPermission.value
        elif apiPermission == APIPermission.hadoop and self.hadoopAble():
            self.apiPermission = tmpApiPermission - apiPermission.value
        elif apiPermission == APIPermission.insert and self.insertAble():
            self.apiPermission = tmpApiPermission - apiPermission.value
        elif apiPermission == APIPermission.createdb and self.createdbAble():
            self.apiPermission = tmpApiPermission - apiPermission.value
        elif apiPermission == APIPermission.search and self.searchAble():
            self.apiPermission = tmpApiPermission - apiPermission.value
        elif apiPermission == APIPermission.none:
            pass
        else:  # all or default
            self.apiPermission = APIPermission.none.value

    # IP白名单相关方法
    def getIpWhiteList(self) -> List[str]:
        return self.ipWhiteList

    def setIpWhiteList(self, ipWhiteList: List[str]):
        self.ipWhiteList = ipWhiteList

    def appendIpWhiteRules(self, ipWhiteRules: List[str]):
        if self.ipWhiteList is None:
            self.ipWhiteList = ipWhiteRules
        else:
            self.ipWhiteList.extend(ipWhiteRules)

    def appendIpWhiteRule(self, ipWhiteRule: str):
        if self.ipWhiteList is None:
            self.ipWhiteList = []
        if not self.checkEmpty(ipWhiteRule):
            self.ipWhiteList.append(ipWhiteRule)

    def removeIpWhiteRule(self, ipWhiteRule: str) -> bool:
        if self.ipWhiteList is None:
            self.ipWhiteList = []
        if ipWhiteRule in self.ipWhiteList:
            self.ipWhiteList.remove(ipWhiteRule)
            return True
        return False

    # IP黑名单相关方法
    def getIpBlackList(self) -> List[str]:
        return self.ipBlackList

    def setIpBlackList(self, ipBlackList: List[str]):
        self.ipBlackList = ipBlackList

    def appendIpBlackRules(self, ipBlackRules: List[str]):
        if self.ipBlackList is None:
            self.ipBlackList = ipBlackRules
        else:
            self.ipBlackList.extend(ipBlackRules)

    def appendIpBlackRule(self, ipBlackRule: str):
        if self.ipBlackList is None:
            self.ipBlackList = []
        if not self.checkEmpty(ipBlackRule):
            self.ipBlackList.append(ipBlackRule)

    def removeIpBlackRule(self, ipBlackRule: str) -> bool:
        if self.ipBlackList is None:
            self.ipBlackList = []
        if ipBlackRule in self.ipBlackList:
            self.ipBlackList.remove(ipBlackRule)
            return True
        return False

    # RPC相关方法
    def writeTo(self) -> PermissionRPC.TRSUserRPC:
        trsUserBuilder = PermissionRPC.TRSUserRPC()
        trsUserBuilder.name = self.name
        trsUserBuilder.API = self.apiPermission
        trsUserBuilder.CONSOLE = self.consolePermission
        trsUserBuilder.comment = self.comment
        trsUserBuilder.enable = self.enable
        trsUserBuilder.createdate = self.createDate
        trsUserBuilder.updatedate = self.updateDate
        trsUserBuilder.ownertype = self.ownerType

        selschema = self.defSchema.strip() if self.defSchema else ""
        if self.schemas and len(self.schemas) > 0:
            schemaArr = list(self.schemas)
            for i, schema in enumerate(schemaArr):
                if self.defSchema and self.defSchema == schema:
                    continue
                if (self.defSchema and self.defSchema.strip()) or i > 0:
                    selschema += ","
                selschema += schema
        trsUserBuilder.selschema = selschema

        ipaddress = ""
        if self.ipWhiteList:
            ipaddress += ",".join(ip for ip in self.ipWhiteList if not self.checkEmpty(ip))
        ipaddress += ";"
        if self.ipBlackList:
            ipaddress += ",".join(ip for ip in self.ipBlackList if not self.checkEmpty(ip))
        trsUserBuilder.ipaddress = ipaddress

        return trsUserBuilder

    @staticmethod
    def readFrom(userRpc: PermissionRPC.TRSUserRPC):
        user = TRSUser()
        user.setName(userRpc.name)
        schemas = userRpc.selschema
        if not TRSUser.checkEmpty(schemas):
            schemaArr = schemas.split(",")
            user.setDefSchema(schemaArr[0])
            user.addSchemas(schemaArr)
        user.setCreateDate(userRpc.createdate)
        user.setUpdateDate(userRpc.updatedate)
        user.setComment(userRpc.comment)
        user.setEnable(userRpc.enable)
        user.setConsolePermission(CONSOLEPermission.valueOf(userRpc.CONSOLE))
        user.apiPermission = userRpc.API
        user.ownerType = userRpc.ownertype
        user.appendIpBlackRule(userRpc.black_ips.split(","))
        user.appendIpWhiteRules(userRpc.white_ips.split(","))
        return user

    def print(self) -> str:
        formatter = []
        formatter.append(f"{{name={self.name},")
        formatter.append(f"schemas={self.schemas},")
        formatter.append(f"defSchema={self.defSchema},")
        formatter.append(f"enable={self.enable},")
        formatter.append(f"ownertype={self.ownerType},")
        formatter.append(f"console permission={self.getConsolePermission()},")
        formatter.append("api permission=[")
        
        apiPermissions = self.getApiPermission()
        if apiPermissions is None:
            formatter.append("none")
        else:
            formatter.append(",".join(str(p) for p in apiPermissions))
        
        formatter.append("],")
        formatter.append(f"create date={self.createDate},")
        formatter.append(f"update date={self.updateDate},")
        formatter.append("ipWhiteList=[")
        if self.ipWhiteList:
            formatter.append(",".join(self.ipWhiteList))
        formatter.append("],")
        formatter.append("ipBlackList=[")
        if self.ipBlackList:
            formatter.append(",".join(self.ipBlackList))
        formatter.append("]}")
        
        return "\n".join(formatter)

    @staticmethod
    def checkEmpty(s: str) -> bool:
        return s is None or s.strip() == ""
