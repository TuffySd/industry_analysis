#!/usr/bin/env python
# -*- coding: utf-8 -*-

import os
import gzip
from typing import List, Dict, Optional, Callable, Iterator
from io import TextIOWrapper
from dataclasses import dataclass

@dataclass
class TrsRecord:
    """TRS记录类，用于存储单条记录的数据"""
    fields: Dict[str, str]

class IRewriteFieldValue:
    def rewrite(self, value: str) -> str:
        raise NotImplementedError("Subclass must implement abstract method")

class TRSFileParser:
    DEFAULT_PREFIX = "{~!@#$%^&*}"
    
    def __init__(self):
        self.prefix = None
        self.file_reader = None
        self.file_stream = None
        self.coldata = []
        self.encoding = "GB18030"
        self.options = None
        self.record_count = -1
        self.rewrite_field = {}
        self._current_record: Dict[str, str] = {}
        self._current_field_name: Optional[str] = None
        self._current_field_data: List[str] = []

    def _trim_header(self, input_str: str) -> str:
        """去除BOM头"""
        if input_str.startswith('\ufeff'):
            return input_str[1:]
        return input_str

    def _is_record_header(self, line: str) -> bool:
        """检查记录头部<REC>标记"""
        if self.prefix is None:
            if line.startswith(self.DEFAULT_PREFIX + "<REC>") or line.startswith(self.DEFAULT_PREFIX + "<rec>"):
                self.prefix = self.DEFAULT_PREFIX
                return True
            elif line.strip().startswith("<REC>") or line.strip().startswith("<rec>"):
                return True
            return False

        if line.startswith(self.prefix + "<REC>") or line.startswith(self.prefix + "<rec>"):
            return True
        return False

    def _parse_column_name(self, line: str, start: int, end: int) -> Optional[str]:
        """解析字段名"""
        # 检查前缀
        if self.prefix is not None:
            if line.startswith(self.prefix):
                start += len(self.prefix)
            else:
                return None
        elif line.startswith(self.DEFAULT_PREFIX):
            start += len(self.DEFAULT_PREFIX)

        # 检查<字段名>=字段值
        if end <= start or end + 1 >= len(line):
            return None
        if line[start] != '<' or line[end] != '>' or line[end + 1] != '=':
            return None

        # 检查字段名
        field_name = line[start + 1:end]
        for c in field_name:
            if not (c.isalnum() or c in '-_' or ord(c) >= 0x80):
                return None

        return field_name

    def _stream_open(self, file_path: str, options: Dict[str, str]) -> None:
        """打开文件流"""
        try:
            if options and "parser.trs.charset" in options:
                self.encoding = options["parser.trs.charset"]

            if file_path:
                if file_path.endswith(".gz"):
                    self.file_stream = gzip.open(file_path, 'rb')
                else:
                    self.file_stream = open(file_path, 'rb')
                self.file_reader = TextIOWrapper(self.file_stream, encoding=self.encoding)
        except Exception as ex:
            raise Exception(str(ex))

    def _stream_close(self) -> None:
        """关闭文件流"""
        if self.file_reader:
            try:
                self.file_reader.close()
            except:
                pass
        if self.file_stream:
            try:
                self.file_stream.close()
            except:
                pass

    def _stream_readline(self) -> Optional[str]:
        """读取文本行"""
        try:
            return self.file_reader.readline()
        except Exception as e:
            raise Exception(str(e))

    def open(self, file_path: str, options: Dict[str, str] = None) -> Iterator[TrsRecord]:
        """打开TRS文件并返回记录迭代器"""
        self.options = options
        try:
            if options:
                self.prefix = options.get("parser.trs.prefix")

            self._stream_open(file_path, options)

            line = self._stream_readline()
            if line:
                line = self._trim_header(line)
            while line:
                if self._is_record_header(line):
                    break
                line = self._stream_readline()

            while True:
                record = self._parse_next_record()
                if record is None:
                    break
                yield record

        except Exception as ex:
            raise Exception(str(ex))
        finally:
            self.close()

    def _parse_next_record(self) -> Optional[TrsRecord]:
        """解析下一条记录"""
        self._current_record = {}
        self._current_field_name = None
        self._current_field_data = []

        while True:
            line = self._stream_readline()
            if line is None or self._is_record_header(line):
                # 保存最后一个字段
                if self._current_field_name is not None:
                    value = self._rewrite_value(
                        self._current_field_name,
                        "\r\n".join(self._current_field_data)
                    )
                    self._current_record[self._current_field_name] = value

                if not self._current_record:
                    return None
                return TrsRecord(fields=self._current_record)

            if not line.strip():
                continue

            col_length = 66
            if self.prefix:
                col_length = len(self.prefix) + 66
            column_line = line[:min(col_length, len(line))]
            column_pos = column_line.find('>')
            field_name = self._parse_column_name(column_line, 0, column_pos) if column_pos > 0 else None

            if field_name is None:
                if self._current_field_name is not None:
                    self._current_field_data.append(line)
            else:
                # 保存前一个字段
                if self._current_field_name is not None:
                    value = self._rewrite_value(
                        self._current_field_name,
                        "\r\n".join(self._current_field_data)
                    )
                    self._current_record[self._current_field_name] = value

                self._current_field_name = field_name
                self._current_field_data = [line[column_pos + 2:]]

    def get_next_record(self, field_names: List[str], field_values: List[str]) -> int:
        """获取下一条记录（已废弃，请使用迭代器方式）"""
        raise NotImplementedError("This method is deprecated. Please use the iterator pattern instead.")

    def close(self) -> None:
        """关闭文件"""
        self._stream_close()

    def _rewrite_value(self, field: str, value: str) -> str:
        """重写字段值"""
        method = self.rewrite_field.get(field) or self.rewrite_field.get("*")
        return method.rewrite(value) if method else value

    def add_rewrite_field_method(self, field: str, method: IRewriteFieldValue) -> None:
        """添加字段重写方法"""
        self.rewrite_field[field] = method

    def get_field_names(self, trs_file_path: str, options: Dict[str, str] = None) -> Optional[List[str]]:
        """获取字段名列表"""
        fields = []
        encoding = options.get("parser.trs.charset", "GB18030") if options else "GB18030"

        try:
            if trs_file_path.endswith(".gz"):
                with gzip.open(trs_file_path, 'rb') as f:
                    reader = TextIOWrapper(f, encoding=encoding)
                    fields = self._parse_field_names(reader)
            else:
                with open(trs_file_path, 'rb') as f:
                    reader = TextIOWrapper(f, encoding=encoding)
                    fields = self._parse_field_names(reader)
        except Exception as ex:
            raise Exception(str(ex))

        return fields if fields else None

    def _parse_field_names(self, reader: TextIOWrapper) -> List[str]:
        """解析字段名"""
        fields = []
        line = reader.readline()
        
        # 查找<REC>
        while line:
            if self._is_record_header(line):
                break
            line = reader.readline()

        # 查找<字段名>=字段值
        while line:
            if self._is_record_header(line) and fields:
                break
            if line.strip():
                col_line = line[:min(1024, len(line))]
                col_pos = col_line.find('>')
                field_name = self._parse_column_name(col_line, 0, col_pos) if col_pos > 0 else None
                if field_name:
                    fields.append(field_name)
            line = reader.readline()

        return fields
