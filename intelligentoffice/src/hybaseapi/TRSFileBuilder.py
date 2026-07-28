import os
import gzip
from typing import Dict, List, Optional
from decimal import Decimal

class TRSFileBuilder:
    prefix = None
    charset = "GB18030"
    append = False
    KEY_MAX_FILE_SIZE = "export.file.maxsize"
    maxFileSize = 2 * 1024 * 1024 * 1024  # 2GB
    basePath = ""
    baseFile = None
    fileOrd = 0
    curFile = None
    curWriter = None
    curRenew = False
    totalRecordCount = 0
    totalFileList = []

    def __init__(self, filePath: str, append: bool, options: Optional[Dict] = None):
        if filePath is None:
            raise Exception("filePath is None")
        self.basePath = filePath
        # 确保目录存在
        os.makedirs(os.path.dirname(os.path.abspath(filePath)), exist_ok=True)
        # 根据append参数决定打开模式
        mode = 'a' if append else 'w'
        self.baseFile = open(self.basePath, mode)
        self.curFile = open(filePath, mode)
        self.append = append

        if options is not None:
            if self.KEY_MAX_FILE_SIZE in options:
                val = int(options.get(self.KEY_MAX_FILE_SIZE))
                if val >= 1 * 1024 * 1024:
                    self.maxFileSize = val
            self.prefix = options.get("parser.trs.prefix")

    def get_data_dir(self) -> str:
        try:
            parent = os.path.dirname(os.path.abspath(self.curFile.name))
            return parent
        except Exception:
            path = self.curFile.name
            pos = path.rfind(os.sep)
            return path[:pos] if pos >= 0 else ""

    def onBegin(self) -> None:
        self.reopen_writer(0)

    def onRecord(self, record) -> bool:
        if self.totalRecordCount % 10000 == 0:
            if os.path.getsize(self.curFile.name) > self.maxFileSize:
                self.reopen_writer(self.fileOrd + 1)
                self.fileOrd += 1

        if self.prefix is not None:
            self.curWriter.write(self.prefix)
        
        self.curWriter.write("<REC>\n")
        
        for col_name, column in record.getColumnMap().items():
            if column is None or (not self.curRenew and not (hasattr(column, 'strValue') and column.strValue) and not (hasattr(column, 'files') and column.files)):
                continue

            if self.prefix is not None:
                self.curWriter.write(self.prefix)
            
            self.curWriter.write(f"<{column.name}>= ")
            
            if hasattr(column, 'files') and column.files:
                file_list = column.files
                if len(file_list.files) > 0:
                    file_names = []
                    for file in file_list.files:
                        file_names.append(f"@{file.name}")
                    self.curWriter.write(";".join(file_names))

            if hasattr(column, 'strValue'):
                self.curWriter.write(column.strValue)
            
            self.curWriter.write("\n")

        self.curRenew = False
        self.totalRecordCount += 1
        return True

    def onEnd(self) -> None:
        if self.curWriter is not None:
            self.curWriter.close()
            self.curWriter = None

    def reopen_writer(self, times: int) -> None:
        try:
            if self.curWriter is not None:
                self.curWriter.close()

            # 检查扩展名
            base_name = os.path.basename(self.basePath)
            pos = base_name.find(".")
            if pos < 0:
                raise Exception(f"bad suffix: {self.basePath}")

            # 生成新文件名
            old_name = base_name
            new_name = f"{old_name[:pos]}_{times:04d}{old_name[pos:]}"
            
            if times == 0:
                self.curFile = open(self.basePath, 'w' if not self.append else 'a')
            else:
                new_path = os.path.join(os.path.dirname(self.basePath), new_name)
                self.curFile = open(new_path, 'w')

            # 构造输出流
            if old_name.endswith(".gz"):
                self.curWriter = gzip.open(self.curFile, 'wt', encoding=self.charset)
            else:
                self.curWriter = open(self.curFile.name, 'w', encoding=self.charset)

        except Exception as e:
            raise Exception(f"Failed to reopen writer: {str(e)}")

        self.curRenew = True
        self.totalFileList.append(self.curFile.name)

    def set_charset_name(self, cs: str) -> None:
        if cs is not None:
            self.charset = cs

    def get_charset_name(self) -> str:
        return self.charset

    def get_current_file(self):
        return self.curFile

    def get_files(self) -> List[str]:
        return self.totalFileList
