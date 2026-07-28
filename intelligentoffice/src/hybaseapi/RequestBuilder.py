import os

from .TRSConstants import TRSConstants
from .TRSInputColumn import TRSInputColumn
from .TRSInputRecord import TRSInputRecord
from .TRSRPC_pb2 import (
    SearchRPC,
    FileList,
    MaintRPC,
    InputFile,
    Property,
    InputRecord
)
from .OperationParams import OperationParams
import re

from .SearchParams import SearchParams
from .TRSFileParser import TRSFileParser


class RequestBuilder:
    @staticmethod
    def buildAddReq(DBName, records, factory, param: OperationParams):
        if DBName is None:
            raise Exception("DBName can not be null!")
        if records is None or len(records) == 0:
            return None
        textExtractFilter = None
        if param is not None and param.properties.__contains__("server.doc.extract") and param.properties.get(
                "server.doc.extract") is True:
            textExtractFilter = {}
            extractFilter = param.properties.get("doc.extract.suffix.wl")
            if extractFilter is not None:
                wl = {}
                wl |= set((re.split('[,;]', extractFilter.lower())))
                textExtractFilter.update({"wl": wl})
            extractFilter = param.properties.get("doc.extract.suffix.bl")
            if extractFilter is not None:
                bl = {}
                bl |= (set(re.split('[,;]', extractFilter.lower())))
                textExtractFilter.update({"bl": bl})

        builder = MaintRPC.InsertRecordRequest.InsertRecordRequest.newBuilder()
        builder.setSource(DBName)
        i = 0
        for r in records:
            record: InputRecord()
        # try:
        # record = buildRecord(r, factory, True, 0,param, textExtractFilter)

    @staticmethod
    def buildRecord(strSources, strWhere, start, num, params):
        return None

    @staticmethod
    def buildSearchReq(strSources, strWhere, start, num, params: SearchParams):
        searchBuilder = SearchRPC.SearchRecordRequest()
        searchBuilder.source = strSources
        searchBuilder.start = start
        searchBuilder.num = num
        if strWhere is not None:
            searchBuilder.query = strWhere
        searchBuilder.sortMethod = params.getSortMethod().replace("\\s+", "")

        if params.getReadColumns() is not None:
            searchBuilder.readColumns = params.getReadColumns()
        if params.getColorColumns() is not None:
            searchBuilder.colorColumns = params.getColorColumns()
        if params.isQuickSearch() is not None:
            searchBuilder.QuickSearch = bool(params.isQuickSearch())

        searchBuilder.EstimateUnit = int(params.getEstimateUnit())
        searchBuilder.defaultColumn = params.getDefaultColumn()
        searchBuilder.cutSize = params.getCutSize()
        searchBuilder.timeout = params.getTimeOut()
        extOpt = params.getExtendParams()
        for key in extOpt:
            val = str(params.getProperty(key))
            if val is None or len(val) == 0:
                continue

            opt = Property()
            opt.key = key
            opt.value = val
            searchBuilder.opts.append(opt)

        request = searchBuilder
        return request

    @staticmethod
    def buildCategoryQueryReq(sources, query, defaultColumn, categoryColumn, topNum, params: SearchParams):
        cateQueryBuilder = SearchRPC.CategoryQueryRequest()
        cateQueryBuilder.source = sources
        if query is not None:
            cateQueryBuilder.query = query
        cateQueryBuilder.categoryColumn = categoryColumn
        if defaultColumn is not None:
            cateQueryBuilder.defaultColumn = defaultColumn
        if topNum > 256000:
            topNum = 256000
        cateQueryBuilder.num = topNum
        if params is not None:
            for k, v in params.properties.items():
                opt = Property()
                opt.key = k
                opt.value = v
                cateQueryBuilder.opts.append(opt)
        return cateQueryBuilder

    @staticmethod
    def buildFacetQueryReq(sources, query, defaultColumn, categoryColumns, topNum, params: SearchParams):
        facetQueryBuilder = SearchRPC.FacetQueryRequest.newBuilder()
        facetQueryBuilder.setSource(sources)
        if query is not None:
            facetQueryBuilder.setQuery(query)
        if defaultColumn is not None:
            facetQueryBuilder.setDefaultColumn(defaultColumn)
        if topNum > 256000:
            topNum = 256000
        facetQueryBuilder.setNum(topNum)
        for col in categoryColumns:
            colBuilder = SearchRPC.FacetQueryRequest.InputFacetColumn.newBuilder()
            colBuilder.setName(col.getName())
            colBuilder.setStatColumn(col.getStatColumn())
            colBuilder.setFunction(col.getStatFunction())
            if col.hasFacetLabels():
                colBuilder.setFacetlabels(col.getFacetLabels())
            if col.hasMaxSize():
                colBuilder.setMaxResultsetSize(col.getMaxSize())
            options = col.getAllOptions()
            for key in options.keys():
                colBuilder.addOpts(Property.newBuilder().setKey(key).setValue(options.get(key)))
            facetQueryBuilder.addFacetColumn(colBuilder.build())
        if params is not None:
            for k, v in params.properties.items():
                opt = Property.newBuilder()
                opt.setKey(k)
                opt.setValue(v)
                facetQueryBuilder.addOpts(opt.build())
        return facetQueryBuilder.build()

    @staticmethod
    def buildExpressionQueryReq(sources, query, expression, params):
        builder = SearchRPC.ExpressionQueryRequest()
        builder.source = sources
        if query is not None:
            builder.query = query
        builder.expression = expression
        if params is not None:
            for k, v in params.properties.items():
                opt = Property()
                opt.key = k
                opt.value = v
                builder.opts.append(opt)
        return builder

    @staticmethod
    def buildInputRecord(inputRecord: TRSInputRecord, isNew, size, params: OperationParams):
        if inputRecord is None:
            return
        builder = InputRecord()
        builder.boost = inputRecord.getBoost()

        if not isNew:
            if inputRecord.getUid() is not None:
                builder.uid = inputRecord.getUid()
                size = len(inputRecord.getUid()) + size
            else:
                uniqueSearch = params.getProperty("unique.column.search")
                if uniqueSearch is None or not uniqueSearch:
                    raise Exception("更新记录没有指定uid")
        fieldNum = inputRecord.getColumnCount()
        fields = inputRecord.getColumns()
        skipFileError = False
        if params.getProperty("skip.file.error") is not None:
            skipFileError = params.getProperty("skip.file.error")
        skipErrorRec = False
        if params.getProperty("insert.skip.error") is not None:
            skipErrorRec = params.getProperty("insert.skip.error")

        i = 0
        while i < fieldNum:
            f: TRSInputColumn = list(fields)[i]
            valueString = f.getValue()
            fieldBuilder: InputRecord.InputColumn = InputRecord.InputColumn()
            fieldBuilder.boost = f.getBoost()
            fieldBuilder.name = f.getName()
            size = size + len(f.getName())

            if valueString is None or len(valueString) == 0:
                fieldBuilder.nullValue = True
            elif f.getColumnType() == TRSConstants.FILE_TYPE or f.getColumnType() == TRSConstants.DOCUMENT_TYPE:
                raise Exception("暂不支持导入文件")
                # fl = FileList()
                # paths = valueString.split(TRSConstants.DEFALT_COLUMN_SEPCHAR)
                # for path in paths:
                #     if os.path.exists(path) and os.path.isfile(path):
                #         continue
                #     inputFile = RequestBuilder.parseInputFile(path)
                #     fl.files.append(inputFile)

            else:
                fieldBuilder.strValue = valueString
                size = size + len(valueString)
            i = i + 1
            builder.columns.append(fieldBuilder)
        return [builder, size]

    @staticmethod
    def parseInputFile(file):
        inputFile = InputFile()
        inputFile.isDir = os.path.isdir(file)
        inputFile.fileLength = os.path.getsize(file)
        filename, extensionName = os.path.splitext(file)
        inputFile.name = filename
        inputFile.suffix = extensionName
        inputFile.uri = file
        return inputFile

    @staticmethod
    def buildDeleteReqByID(DBName: str, uids: [], options: {}):
        if DBName is None:
            raise Exception("DBName can not be null！")
        builder = MaintRPC.DeleteRecordRequest()
        builder.source = DBName
        if uids is not None:
            builder.id.extend(uids)
        if options is not None:
            for item in list(options.items()):
                builder.options.append(item)
        return builder

    @staticmethod
    def buildDeleteReqByQuery(DBName: str, query: [], param: SearchParams):
        builder = MaintRPC.DeleteRecordRequest()
        builder.source = DBName
        if query is not None:
            builder.query.extend(query)
        if param is not None:
            for item in list(param.properties.items()):
                builder.options.append(item)
        return builder

    @staticmethod
    def buildRecordWithRecords(builder, records):
        """
        构建记录对象
        :param builder: 待构建的记录对象
        :param records: TRSRecord列表
        :return: 字段名称与字段值的总字节数目
        """
        add_size = 0
        
        for record in records:
            field_builder = InputRecord.InputColumn()
            
            # 获取字段名和值
            for col_name, col in record.recColumnsData.items():
                if col is None:
                    continue
                    
                field_builder.name = col_name
                add_size += len(col_name)
                
                # 处理文件类型
                if hasattr(col, 'files') and col.files and len(col.files.files) > 0:
                    field_builder.files.CopyFrom(col.files)
                # 处理字符串值
                elif hasattr(col, 'strValue'):
                    field_builder.strValue = col.strValue
                    add_size += len(col.strValue)
                # 处理浮点向量
                elif hasattr(col, 'floatVectors'):
                    field_builder.floatVectors.extend(col.floatVectors)
                
                builder.columns.append(field_builder)
                
        return add_size

    @staticmethod
    def buildRecordFromParser(parser: TRSFileParser, batch_size: int = 1000,request=None):
        """
        从TRSFileParser直接读取记录并构建
        :param builder: 待构建的记录对象
        :param parser: TRSFileParser实例
        :param batch_size: 批处理大小
        :return: 成功处理的记录数和总大小
        """

        add_size = 0
        processed_count = 0
        
        try:
            for record in parser.open(parser.file_path):
                builder = InputRecord()
                builder.boost = 1.0
                field_num = len(record.fields)
                i = 0
                while i < field_num:
                    field_name = list(record.fields.keys())[i]
                    field_value = record.fields[field_name]
                    
                    if field_value is None or len(str(field_value)) == 0:
                        i += 1
                        continue
                        
                    field_builder = InputRecord.InputColumn()
                    field_builder.name = field_name
                    add_size += len(field_name)
                    
                    field_builder.strValue = str(field_value)
                    add_size += len(str(field_value))
                    
                    builder.columns.append(field_builder)
                    print(f"field_builder: {field_builder} field_value: {field_value}")
                    i += 1
                
                processed_count += 1
                request.record.append(builder)
                print(f"processed_count: {processed_count} ")
                if processed_count >= batch_size:
                    break
                    
        except Exception as e:
            raise Exception(f"从TRS文件读取记录失败: {str(e)}")
            
        return builder, processed_count, add_size

    @staticmethod
    def buildRecordWithFields(builder, field_names, field_alias, all_fields, field_values, f_parent, factory=None, skip_error_rec=False, skip_file_error=False, text_extract_filter=None):
        """
        构建记录对象
        :param builder: 待构建的记录对象
        :param field_names: 字段名称列表
        :param field_alias: 字段别名字典
        :param all_fields: 所有字段信息字典
        :param field_values: 字段值列表，与字段名称对应
        :param f_parent: 装库文件的父目录
        :param factory: 文本提取工厂
        :param skip_error_rec: 是否跳过错误记录
        :param skip_file_error: 是否跳过文件错误
        :param text_extract_filter: 文本提取过滤器
        :return: 字段名称与字段值的总字节数目
        """
        add_size = 0
        field_num = len(field_names)
        
        for i in range(field_num):
            col_value = field_values[i]
            if col_value is None or len(col_value) == 0:
                continue
                
            field_builder = InputRecord.InputColumn()
            
            # 获取字段名（考虑别名）
            col_name = field_alias.get(field_names[i], field_names[i])
            
            # 获取字段信息
            col = all_fields.get(col_name)
            if col is None:
                continue
                
            field_builder.name = col_name
            add_size += len(col_name)
            
            # 处理文档和二进制文件
            col_type = col.getColType()
            str_col_value = str(col_value)
            empty_value = ""
            
            if (col_type == TRSConstants.BIT_TYPE or col_type == TRSConstants.DOCUMENT_TYPE) and str_col_value.startswith("@"):
                tokens = re.split('[;\t\n\r\f]', str_col_value)
                file_list = FileList()
                
                for p in tokens:
                    if not p.startswith("@") or len(p) >= 512:
                        break
                        
                    # 处理文件名
                    p = p[1:]  # 移除@符号
                    splits = re.split(r'\^|\|', p.strip())
                    path = splits[0] if splits else p
                    file_path = os.path.join(f_parent, path) if not os.path.exists(path) else path
                    
                    if not os.path.exists(file_path) or os.path.isdir(file_path):
                        if not skip_file_error and col_type == TRSConstants.BIT_TYPE:
                            if skip_error_rec:
                                return -1
                            else:
                                raise IOError(f"File[{path}] not exist or it's directory!")
                        continue
                        
                    input_file = RequestBuilder.parseInputFile(file_path)
                    file_list.files.append(input_file)
                    
                if len(file_list.files) > 0:
                    field_builder.files.CopyFrom(file_list)
                    if all_fields[col_name].getColType() == TRSConstants.DOCUMENT_TYPE and factory is not None:
                        content = RequestBuilder.extractFiles(file_list.files, factory, text_extract_filter)
                        if content and len(content) > 0:
                            if len(content) > 5000000:
                                content = content[:5000000]
                            field_builder.strValue = content
                            add_size += len(content)
                elif col.getColType() == TRSConstants.BIT_TYPE:
                    field_builder.strValue = empty_value
                    add_size += len(empty_value)
                else:
                    field_builder.strValue = str_col_value
                    add_size += len(str_col_value)
            else:
                field_builder.strValue = str_col_value
                add_size += len(str_col_value)
                
            builder.columns.append(field_builder)
            
        return add_size
