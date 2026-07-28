from datetime import time
import time
import random
import re

import requests
import urllib
import base64
import warnings

from src.hybaseapi import OperationParams

from .RequestBuilder import RequestBuilder
from .ResultSetParser import ResultSetParser
from .TRSConstants import TRSConstants
from .TRSDatabase import TRSDatabase, DBRequestBuilder
from .TRSRPC_pb2 import SearchRPC, MaintRPC, SchemaRPC, Report, PermissionRPC, Property
from .TRSResultSet import TRSResultSet
from .ConnectParams import ConnectParams
from .OptimizeSearchSimple import OptimizeSearchSimple
from .SearchParams import SearchParams
from .TRSUser import TRSUser
from .TRSSchema import TRSSchema
from .TRSFileParser import TRSFileParser


class TRSConnection:
    closed = False
    loadingExtractorFailed = False
    loadingThreads = 0
    INSERT_SKIP_ERROR = "insert.skip.error"
    SKIP_FILE_ERROR = "skip.file.error"
    HYBASE_HEADER_LENGTH = "X-Hybase-HeaderLength"
    SIZE_1M = 1024 * 1024
    SIZE_1G = 1024 * SIZE_1M
    MAX_RESPONSE_SIZE = 64 * SIZE_1M
    DefaultSoTimeOut = 5 * 60 * 1000
    API_URL_SCHEMA = "/api/schema.do"

    def __init__(self, serverList, userID, password, params: ConnectParams):
        self.failedHosts = {}
        self.serverURL = serverList
        self.randomServerList = []
        self.randomServerList.extend(re.split('[,;]', serverList))
        self.randomServerLast = None
        self.userID = userID
        self.password = password
        self.params = params
        self.http4ShortClient = None
        self.http4LongClient = None

    def getHttp4ShortClient(self):
        return self.http4ShortClient

    def getHttp4LongClient(self):
        return self.http4LongClient

    def String(self):
        return self.serverURL

    def getUserID(self):
        return self.userID

    def getPassword(self):
        return self.password

    def getConnectParams(self):
        return self.connectParams

    def getLastConnectURL(self):
        return self.randomServerList

    def sendHttpRequest(self, urlPath, isLongRequest, isRandom, priorIndex,
                        soTimeOut=TRSConstants.DEFAULT_TIMEOUT, data=None, newHeader={}):
        response = None
        retryCount = 0
        headers = {**{"X-Hybase-UserID": self.userID, "X-Hybase-Password": self.password}, **newHeader}
        curServer = self.selectServer(isRandom, priorIndex)
        while retryCount < len(self.randomServerList) and curServer is not None:
            curServer = self.selectServer(isRandom, priorIndex)
            retryCount += 1
            # 根据文档例子，HTTPSConnection()参数是host，request里设置post/get和path
            if isLongRequest:
                # 长连接不设置超时
                res = requests.post(url=curServer + urlPath, data=data, headers=headers)
            else:
                if soTimeOut < self.DefaultSoTimeOut:
                    soTimeOut = self.DefaultSoTimeOut
                    res = requests.post(url=curServer + urlPath, data=data, headers=headers, timeout=soTimeOut)
            break
        if res is None:
            raise Exception("no server is available!")
        return res

    def executeCommand(self, cmd, params):
        ret = ""
        path = "/api/cmd.do?cmd=" + cmd + ""
        sb = ""
        for k, v in params:
            if len(sb) > 0:
                sb = sb + "\u0001"
            sb = sb + k + "=" + v
        # java源码 req.get().setEntity(new ByteArrayEntity(sb.toString().getBytes("UTF-8")));
        # 未对sb做处理，环境搭建好后通过fiddle检查传递的数据
        response = requests.post(url=self.serverURL + path, data=sb)
        return response.text

    def checkFailedHosts(self):
        if len(self.failedHosts) == 0:
            return
        recycledHosts = []
        for host in self.failedHosts.keys():
            if time.time() > (self.failedHosts.get(host) + 30 * 1000):
                recycledHosts.append(host)
        for s in recycledHosts:
            self.failedHosts.pop(s)

    def selectServer(self, isRandom, priorIndex):
        self.checkFailedHosts()

        if priorIndex != -1:
            idx = priorIndex
        else:
            try:
                idx = self.randomServerList.index(self.randomServerLast)
            except ValueError:
                idx = -1
            if idx < 0 or idx >= len(self.randomServerList) or isRandom:
                idx = random.randint(0, len(self.randomServerList))
        selectedAddr = None
        i = 0
        while i < len(self.randomServerList):
            selectedAddr = self.randomServerList[(i + idx) % len(self.randomServerList)]
            if not self.failedHosts.__contains__(selectedAddr):
                self.randomServerLast = selectedAddr
                return selectedAddr
            i += 1
        return selectedAddr

    def getPriorIP(self, strWhere):
        if len(self.randomServerList) > 1 and strWhere is not None:
            return random.randint(0, len(self.randomServerList))
        else:
            return -1

    def executeSelect(self, strSources, strWhere, start, recordNum, params: SearchParams):
        if params is None:
            raise Exception("params can't be null!")
        if strSources is None:
            raise Exception("strSources can't be null!")
        if start < 0 or recordNum < 0:
            raise Exception("start or recordNum paramter can't be negative!")
        if strWhere is None:
            strWhere = "*:*"

        resultSet: TRSResultSet
        searchReponse: SearchRPC.SearchRecordResponse
        path = "/api/search.do"
        params.setProperty("read.batch.partial", True)
        request = RequestBuilder.buildSearchReq(strSources, strWhere, start, recordNum, params)

        priorIP = self.getPriorIP(strWhere)
        response = self.sendHttpRequest(path, False, False, priorIP, params.getTimeOut() * 1000,
                                        request.SerializeToString())
        searchReponse = SearchRPC.SearchRecordResponse()

        with warnings.catch_warnings(record=True) as w:
            try:
                searchReponse.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        resultSet = ResultSetParser.processSearchResponse(searchReponse, self)
        resultSet.setStart(start)
        resultSet.setSearchRequest(request)
        resultSet.setSearchParams(params)
        return resultSet

    def executeSelectNoSort(self, strSources, strWhere, start, recordNum, params: SearchParams):
        if strSources is None:
            raise Exception("strSources can't be null!")
        if params is None:
            raise Exception("params can't be null!")
        if start < 0 or recordNum < 0:
            raise Exception("start or recordNum paramter can't be negative!")
        if strWhere is None:
            strWhere = "*:*"

        sr = RequestBuilder.buildSearchReq(strSources, strWhere, start, recordNum,
                                           params)
        reqBuilder = MaintRPC.ExportRecordRequest()
        reqBuilder.source = strSources
        reqBuilder.searchRequest.CopyFrom(sr)
        request = reqBuilder

        path = "/api/exportrecords.do?action=getExportID"
        response = self.sendHttpRequest(path, True, False, -1, data=request.SerializeToString())
        exportVersion = 7
        versionHeader = response.headers["Export-Version"]
        if versionHeader is not None:
            exportVersion = int(versionHeader)
        exportRecordResponse = MaintRPC.ExportRecordResponse()
        with warnings.catch_warnings(record=True) as w:
            try:
                exportRecordResponse.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return ResultSetParser.parserExportRecordResponse(exportRecordResponse, self, exportVersion)

    def executeOptimizeSelect(self, strSources, where: OptimizeSearchSimple, start, recordNum, params: SearchParams):
        if where is None:
            return self.executeSelect(strSources, "*:*", start, recordNum, params)
        strWhere = where.genWhereString()
        whereParams = where.genParamsMap()
        if whereParams is None or len(whereParams) == 0:
            return self.executeSelect(strSources, strWhere, start, recordNum, params)

        if params is None:
            raise Exception("params can't be null!")

        params.setProperty("search.optimize.type", "OptimizeSearch1")

        for k, v in whereParams.items():
            str = v.decode();
            params.setProperty(k, v)
        return self.executeSelect(strSources, strWhere, start, recordNum, params)

    def executeSelectQuick(self, strSources, strWhere, estimateUnit, start, recordNum, params: SearchParams):
        if params is None:
            raise Exception("params can't be null!")
        params.setEstimateUnit(estimateUnit)
        params.setQuickSearch(True)
        return self.executeSelect(strSources, strWhere, start, recordNum, params)

    def executeAsynSelect(self, strSources, strWhere, start, recordNum, params: SearchParams):
        if params is None:
            raise Exception("params can't be null!")
        params.setProperty("asynsearch.mask", "1")
        return self.executeSelect(strSources, strWhere, start, recordNum, params)

    def getAsynSelectResult(self, searchID):
        if searchID is None or len(searchID) == 0:
            raise Exception("searchID can't be null!")
        path = "/api/getasynresult.do?searchid=" + searchID
        response = self.sendHttpRequest(path, False, False, -1)
        searchReponse = SearchRPC.SearchRecordResponse.ParseFromString(response.read())
        with warnings.catch_warnings(record=True) as w:
            try:
                searchReponse = SearchRPC.SearchRecordResponse.ParseFromString(response.read())
            except Exception as e:
                self.decodeErrorMsg(response.read())
            if w:
                self.decodeErrorMsg(response.read())
        resultSet = ResultSetParser.processSearchResponse(searchReponse, self)
        return resultSet

    def getRecords(self, request: SearchRPC.getRecordsRequest):
        path = "/api/getrecords.do"
        response = self.sendHttpRequest(path, True, False, -1, data=request.SerializeToString())
        searchReponse = SearchRPC.SearchRecordResponse()
        with warnings.catch_warnings(record=True) as w:
            try:
                searchReponse.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return searchReponse

    def categoryQuery(self, strSources, query, defaultColumn, categoryColumn, topNum,
                      params: SearchParams = SearchParams()):
        if strSources is None:
            raise Exception("strSources can't be null!")
        if categoryColumn is None:
            raise Exception("categoryColumn can't be null!")
        if not topNum > 0:
            raise Exception("topNum paramter must be positive!")
        if query is None:
            query = "*:*"

        path = "/api/category.do"
        request = RequestBuilder.buildCategoryQueryReq(strSources, query, defaultColumn, categoryColumn, topNum, params)
        response = self.sendHttpRequest(path, False, False, self.getPriorIP(query), params.getTimeOut() * 1000,
                                        data=request.SerializeToString())
        categoryReponse = SearchRPC.CategoryQueryResponse()
        with warnings.catch_warnings(record=True) as w:
            try:
                categoryReponse.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        resultList = ResultSetParser.processCategoryResponse(categoryReponse)
        return resultList

    def categoryOptimizeQuery(self, strSources, query, defaultColumn, categoryColumn, topNum,
                              params):
        if query is None:
            return self.categoryQuery(strSources, "*:*", defaultColumn, categoryColumn, topNum, params)
        strWhere = query.genWhereString()
        whereParams = query.genParamsMap()
        if whereParams is None or len(whereParams) == 0:
            return self.categoryQuery(strSources, strWhere, defaultColumn, categoryColumn, topNum, params)
        if params is None:
            raise Exception("params can't be null!")
        params.setProperty("search.optimize.type", query.getOptimizeType())
        for k, v in whereParams.items():
            params.setProperty(k, v)
        return self.categoryQuery(strSources, strWhere, defaultColumn, categoryColumn, topNum, params)

    def facetQuery(self, strSources, query, defaultColumn, categoryColumns, topNum, params: SearchParams):
        if strSources is None:
            raise Exception("strSources can't be null!")
        if categoryColumns is None:
            raise Exception("categoryColumn can't be null!")
        if not topNum > 0:
            raise Exception("topNum paramter must be positive!")
        if query is None:
            query = "*:*"

        path = "/api/facet.do"
        request = RequestBuilder.buildFacetQueryReq(strSources, query, defaultColumn,
                                                    categoryColumns, topNum, params)

    def getDatabases(self, DBNames="*", options={}):
        databaseList = None
        path = TRSConstants.API_URL_SCHEMA + "?action=GET_DB" + "&dbname=" + urllib.parse.quote(DBNames)
        request = TRSDatabase.buildListDBRequest(DBNames, options)
        response = self.sendHttpRequest(path, False, False, -1, data=request.SerializeToString())
        result = SchemaRPC.ListDBResponse()
        with warnings.catch_warnings(record=True) as w:
            try:
                result.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        if len(result.db) == 0:
            return []
        databaseList = []
        dbList = result.db
        for db in dbList:
            database = TRSDatabase()
            database.readFromRPC(protoDB=db)
            databaseList.append(database)
        return databaseList

    def expressionQuery(self, strSources, query, expression, params):
        if strSources is None:
            raise Exception("strSources can't be null!")
        if expression is None:
            raise Exception("expression can't be null!")

        if query is None:
            query = "*:*"
        path = "/api/expression.do"
        request = RequestBuilder.buildExpressionQueryReq(strSources, query, expression, params)
        response = self.sendHttpRequest(path, False, False, self.getPriorIP(query),
                                        data=request.SerializeToString(), soTimeOut=params.getTimeOut() * 1000)
        expressionReponse = SearchRPC.ExpressionQueryResponse()
        with warnings.catch_warnings(record=True) as w:
            try:
                expressionReponse.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        result = ResultSetParser.processExpressionResponse(expressionReponse)
        return result

    def close(self):
        if self.closed:
            return

    #         clear Conn Here

    def executeInsert(self, DBName, records, params: OperationParams):
        if DBName is None:
            raise Exception("DBName can not be null!")
        if records is None or len(records) <= 0:
            return

        maxBufferSize = 16 * self.SIZE_1M
        addReq = MaintRPC.InsertRecordRequest()
        addReq.source = DBName

        totalReadSize = 0
        batchStart = 0
        batchEnd = 0
        insertedNum = 0

        if params is not None:
            for key, value in params.properties.items():
                property = Property()
                property.key = key
                property.value = value
                addReq.options.append(property)

        i = 0
        while i < len(records):
            totalReadSize = 0
            batchStart = i
            addReq.ClearField('record')
            while totalReadSize < maxBufferSize and i < len(records):
                recordBuilder = None
                try:
                    buildRet = RequestBuilder.buildInputRecord(records[i], True, totalReadSize, params)
                    recordBuilder = buildRet[0]
                    newBufferSize = totalReadSize + buildRet[1]
                    totalReadSize = newBufferSize
                except BaseException:
                    i = i + 1
                    print("Error while buildRecord")
                if recordBuilder is not None:
                    recordBuilder.tag = i
                    addReq.record.append(recordBuilder)
                i = i + 1
                batchEnd = i
            if len(addReq.record) > 0:
                skipError = False
                if params.getProperty(self.SKIP_FILE_ERROR) is not None:
                    skipError = params.getProperty(self.SKIP_FILE_ERROR)
                insertedNum = insertedNum + self.flushLoadRequest(addReq, skipError)
        return insertedNum

    def flushLoadRequest(self, request: MaintRPC.InsertRecordRequest, skipFileError):
        if len(request.record) == 0:
            return 0
        path = "/api/insertrecords.do"
        response = self.sendHttpRequest(path, True, True, -1,
                                        data=request.SerializeToString(),
                                        newHeader={self.HYBASE_HEADER_LENGTH: str(request.ByteSize())})
        if response.status_code != 200:
            reason = ''
            if ',' in response.reason:
                reason = base64.b64decode(response.reason.split(',')[1])
                reason = reason.decode('utf-8')
            else:
                reason = response.reason
            raise Exception('request error:',response.status_code,' reason:',reason)

        insertedNum = 0

        ret = Report()
        try:
            with warnings.catch_warnings(record=True) as w:
                try:
                    ret.ParseFromString(response.content)
                except Exception as e:
                    if response.reason is not None:
                        self.decodeErrorReason(response.reason)
                    else:
                        self.decodeErrorMsg(response.content)
                if w:
                    if response.reason is not None:
                        self.decodeErrorReason(response.reason)
                    else:
                        self.decodeErrorMsg(response.content)
            while len(request.record) > 0:
                request.record.pop()
            insertedNum = ret.insertedNum
        except Exception as e:
            print(e)
            raise Exception('解析插入响应结果失败') from e
        return insertedNum

    def executeDelete(self, DBName: str, uids: []):
        path = "/api/deleterecords.do"
        option = {}
        request = RequestBuilder.buildDeleteReqByID(DBName, uids, option)
        response = self.sendHttpRequest(path, False, False, -1,
                                        data=request.SerializeToString(),
                                        newHeader={self.HYBASE_HEADER_LENGTH: str(request.ByteSize())})
        ret = Report()
        with warnings.catch_warnings(record=True) as w:
            try:
                ret.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return ret.deletedNum

    def executeDeleteQuery(self, DBName: str, query: str, params: SearchParams, ):
        if query is None or len(query) == 0:
            raise Exception("Query can't be null!")
        qList = [query]
        request = RequestBuilder.buildDeleteReqByQuery(DBName, qList, params);
        path = "/api/deletequery.do"
        response = self.sendHttpRequest(path, False, False, -1,
                                        data=request.SerializeToString(),
                                        newHeader={self.HYBASE_HEADER_LENGTH: str(request.ByteSize())})
        ret = Report()
        with warnings.catch_warnings(record=True) as w:
            try:
                ret.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return ret.deletedNum

    def executeUpdate(self, DBName: str, records: [], params: OperationParams):
        if DBName is None:
            raise Exception("DBName can not be null!")
        if records is None or len(records) == 0:
            return

        builder = MaintRPC.UpdateRecordRequest()
        builder.source = DBName
        skipError = False
        if params.getProperty(self.SKIP_FILE_ERROR) is not None:
            skipError = params.getProperty(self.SKIP_FILE_ERROR)
        builder.skipFileError = skipError
        if params is not None:
            for item in list(params.properties.items()):
                property = Property()
                property.key = item[0]
                property.value = item[1]
                builder.options.append(property)
        MAX_INSERT_SIZE = 16 * self.SIZE_1M
        i = 0
        update_insert_ctn = 0
        while i < len(records):
            totalReadSize = 0
            builder.ClearField('record')
            while totalReadSize < MAX_INSERT_SIZE and i < len(records):
                record = None
                try:
                    buildRet = RequestBuilder.buildInputRecord(records[i], False, totalReadSize, params)
                    record = buildRet[0]
                    totalReadSize = totalReadSize + buildRet[1]
                except BaseException:
                    i = i + 1
                    print("Error while buildRecord")
                if record is not None:
                    record.tag = i
                    builder.record.append(record)
                i = i + 1
                batchEnd = i
            if len(builder.record) > 0:
                update_insert_ctn += self.executeUpdateRequest(DBName, builder, params)
        return update_insert_ctn

    def executeUpdateRequest(self, DBName: str, updateReq: MaintRPC.UpdateRecordRequest, params: OperationParams):
        if updateReq is None:
            return 0
        path = "/api/updaterecords.do"
        response = self.sendHttpRequest(path, True, False, -1,
                                        data=updateReq.SerializeToString(),
                                        newHeader={self.HYBASE_HEADER_LENGTH: str(updateReq.ByteSize())})
        ret = Report()
        with warnings.catch_warnings(record=True) as w:
            try:
                ret.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return ret.updatedNum + ret.insertedNum

    def createDatabase(self, db: TRSDatabase):
        if db.getType() != TRSDatabase.TYPE_ALIAS and db.getType() != TRSDatabase.TYPE_MIRROR and db.getType() != TRSDatabase.TYPE_BALANCE:
            if len(db.addcolumns) == 0 and db.columns is not None:
                for key in db.columns.keys():
                    db.addcolumns.update(key,db.columns.get(key))
            if len(db.addcolumns) == 0:
                raise Exception("no field definition found in database！")

        path = self.API_URL_SCHEMA + "?action=create"
        request = DBRequestBuilder.buildCreateDbReq(db)
        response = self.sendHttpRequest(path, True, False, -1,
                                        data=request.SerializeToString(),
                                        newHeader={self.HYBASE_HEADER_LENGTH: str(request.ByteSize())})
        ret = Report()
        with warnings.catch_warnings(record=True) as w:
            try:
                ret.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return True

    def deleteDatabase(self, dbName:str, recordOnly=True):
        if dbName is None:
            raise Exception("database name can't be null")
        path = TRSConstants.API_URL_SCHEMA + "?action=delete_db" + "&dbname=" + urllib.parse.quote(
            dbName) + "&hybase.drop.records=" + str(recordOnly)
        response = self.sendHttpRequest(path, True, False, -1,)
        ret = Report()
        with warnings.catch_warnings(record=True) as w:
            try:
                ret.ParseFromString(response.content)
            except Exception as e:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
            if w:
                if response.reason is not None:
                    self.decodeErrorReason(response.reason)
                else:
                    self.decodeErrorMsg(response.content)
        return True

    def decodeErrorReason(self,reason = ''):
        msgArray = reason.split(",")
        error_code = msgArray[0]
        errorMsg = msgArray[1]
        decoded_text = base64.b64decode(errorMsg).decode('utf-8')
        error_msg = f"错误代码: {error_code} 错误信息: {decoded_text}"
        raise Exception(f"服务器报错: {error_msg}")

    def decodeErrorMsg(self,html_text):
        html_text = html_text.decode('utf-8')
        base64_pattern = r'<tr><th>MESSAGE:</th><td>(\d+),(.*?)(?=</td>)'
        match = re.search(base64_pattern, html_text)
        error_msg = ''
        if match:
            error_code = match.group(1)  # 错误代码
            encoded_text = match.group(2)  # base64编码的内容
            try:
                # 解码base64字符串
                decoded_text = base64.b64decode(encoded_text).decode('utf-8')
                error_msg = f"错误代码: {error_code} 错误信息: {decoded_text}"
                print(error_msg)
            except Exception as e:
                print(f"错误信息解码失败: {html_text}")
        else:
            print(f"错误信息解码失败: {html_text}")
        if len(error_msg) > 0:
            raise Exception(f"服务器报错: {error_msg}")

    def createUser(self, name: str, pwd: str, selschema: str, comment: str, enable: bool):
        """
        创建用户
        
        Args:
            name: 用户名
            pwd: 密码 
            selschema: 选择的schema
            comment: 备注
            enable: 是否启用
            
        Raises:
            Exception: 当请求失败时抛出异常
        """
        try:
            path = "/api/permission.do?action=createUser"
            
            # 构建请求参数
            params = {
                "name": name,
                "pwd": pwd,
                "selschema": selschema, 
                "comment": comment,
                "enable": str(enable)
            }
            
            # 发送请求
            response = self.sendHttpRequest(
                path,
                False,  # 不是长连接
                False,  # 不随机选择服务器
                -1,     # 优先索引
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
            
            # 检查响应状态
            if response.status_code != 200:
                raise Exception(f"Create user failed with status code: {response.status_code}")
                
        except Exception as e:
            raise Exception(f"Failed to create user: {str(e)}")

    def getTRSUser(self, username: str):
        """
        获取用户信息
        
        Args:
            username: 用户名
            
        Returns:
            TRSUser: 用户对象，如果username为None则返回None
            
        Raises:
            Exception: 当请求失败时抛出异常
        """
        if username is None:
            return None
        
        try:
            path = "/api/permission.do?action=getUserInfo"
            
            # 构建请求参数
            params = {
                "username": username
            }
            
            # 发送请求
            response = self.sendHttpRequest(
                path,
                False,  # 不是长连接
                False,  # 不随机选择服务器
                -1,     # 优先索引
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
            
            # 解析响应
            with warnings.catch_warnings(record=True) as w:
                try:
                    result = PermissionRPC.TRSUserRPC()
                    result.ParseFromString(response.content)
                    return TRSUser.readFrom(result)
                except Exception as e:
                    if response.reason is not None:
                        self.decodeErrorReason(response.reason)
                    else:
                        self.decodeErrorMsg(response.content)
                    raise e
                if w:
                    if response.reason is not None:
                        self.decodeErrorReason(response.reason)
                    else:
                        self.decodeErrorMsg(response.content)

        except Exception as e:
            raise Exception(f"Failed to get user info: {str(e)}")

    def updateTRSUser(self, oldname: str, newUser: TRSUser):
        """更新用户信息"""
        if self.checkEmpty(oldname):
            raise Exception("param: oldname cannot be null")
        if newUser is None:
            raise Exception("param: newUser cannot be null")
        
        try:
            path = "/api/permission.do?action=updateUser"
            requestBuilder = PermissionRPC.UpdateTRSUserRequest()
            requestBuilder.oldname = oldname
            requestBuilder.new_user.CopyFrom(newUser.writeTo())
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=requestBuilder.SerializeToString()
            )
        except Exception as e:
            raise Exception(str(e))

    def deleteTRSUser(self, username: str):
        """删除用户"""
        if self.checkEmpty(username.strip()):
            raise Exception("param: username cannot be null")
        
        try:
            path = "/api/permission.do?action=deleteUser"
            params = {
                "usertodel": username
            }
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
        except Exception as e:
            raise Exception(str(e))

    def changePwd(self, username: str, oldpwd: str, newpwd: str):
        """修改密码"""
        if self.checkEmpty(username):
            raise Exception("param: username cannot be null")
        if self.checkEmpty(newpwd):
            raise Exception("param: newpwd cannot be null")
        if self.userID != "admin" and username != self.userID:
            raise Exception(f"User {self.userID} does not have permission to change user {username}'s password")
        if username == self.userID and self.checkEmpty(oldpwd):
            raise Exception("param: oldpwd cannot be null")
        
        try:
            path = "/api/permission.do?action=changePwd"
            params = {
                "username": username,
                "oldpwd": oldpwd,
                "newpwd": newpwd
            }
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
        except Exception as e:
            raise Exception(str(e))

    def adminChangePwd(self, username: str, newpwd: str):
        """管理员修改密码"""
        if self.userID != "admin":
            raise Exception("Non-admin user login")
        self.changePwd(username, None, newpwd)

    def modifyUserPermission(self, username: str, console: str, api: str):
        """修改用户权限"""
        try:
            path = "/api/permission.do?action=modifyPermission"
            params = {
                "name": username,
                "console": console,
                "api": api
            }
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
        except Exception as e:
            raise Exception(str(e))

    def createSchema(self, schemaName: str, num: int, nodeListStr: str):
        """创建Schema"""
        if self.checkEmpty(schemaName):
            raise Exception("param: schemaName cannot be null")
        if num <= 0:
            raise Exception("param: num must be greater than 0")
        if self.checkEmpty(nodeListStr):
            raise Exception("param: nodeListStr cannot be null or empty")
        
        try:
            path = "/api/permission.do?action=createSchema"
            params = {
                "name": schemaName,
                "subdbnum": str(num),
                "nodelist": nodeListStr
            }
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
        except Exception as e:
            raise Exception(str(e))

    def updateSchema(self, newSchema: 'TRSSchema', redistribute: bool):
        """更新Schema"""
        if newSchema is None:
            raise Exception("newSchema cannot be null")
        
        try:
            path = "/api/permission.do?action=updateSchema"
            requestBuilder = UpdateTRSSchemaRequest()
            requestBuilder.redistributecheck = "on" if redistribute else "off"
            requestBuilder.new_schema.CopyFrom(newSchema.writeTo())
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=requestBuilder.SerializeToString()
            )
        except Exception as e:
            raise Exception(str(e))

    def deleteSchema(self, schemaNames: str):
        """删除Schema"""
        if self.checkEmpty(schemaNames):
            raise Exception("schemas that needs to be deleted cannot be null or empty")
        
        try:
            path = "/api/permission.do?action=deleteSchema"
            params = {
                "schematodel": schemaNames
            }
            
            response = self.sendHttpRequest(
                path,
                False,
                False,
                -1,
                data=urllib.parse.urlencode(params).encode('utf-8'),
                newHeader={"Content-Type": "application/x-www-form-urlencoded"}
            )
        except Exception as e:
            raise Exception(str(e))

    def updateDatabase(self, db: TRSDatabase):
        """
        提交数据库更新操作，目前仅能做到创建数据库后添加字段，修改提交字段别名和备注，需要和TRSDatabase.alterColumn()方法组合使用
        
        Args:
            db: 待更新的数据库对象
            
        Raises:
            Exception: 当请求失败时抛出异常
        """
        if db is None:
            raise Exception("Database object cannot be null")
            
        try:
            # 构建更新请求
            request = DBRequestBuilder.buildUpdateDBRequest(db)
            
            # 发送请求
            path = TRSConstants.API_URL_SCHEMA + "?action=commit"
            response = self.sendHttpRequest(
                path,
                False,  # 不是长连接
                False,  # 不随机选择服务器
                -1,     # 优先索引
                data=request.SerializeToString()
            )
            
            # 清理数据库对象
            db.clear()
            
        except Exception as e:
            raise Exception(f"Failed to update database: {str(e)}")
        
    def loadRecords(self, dbName: str, loadFileName: str):
        """
        从TRS文件加载记录到数据库
        
        Args:
            dbName: 数据库名称
            loadFileName: TRS文件路径
            
        Returns:
            int: 成功加载的记录数
            
        Raises:
            Exception: 当加载失败时抛出异常
        """
        if not dbName:
            raise Exception("数据库名称不能为空")
        if not loadFileName:
            raise Exception("加载文件名不能为空")
            
        try:
            # 创建TRS文件解析器
            parser = TRSFileParser()
            parser.file_path = loadFileName
            
            # 获取字段名列表
            field_names = parser.get_field_names(loadFileName)
            if not field_names:
                raise Exception("无法从TRS文件中获取字段名")
                
            total_inserted = 0
            batch_size = 1000  # 每批处理的记录数
            
            while True:
                # 构建插入请求
                request = MaintRPC.InsertRecordRequest()
                request.source = dbName
                
                # 使用RequestBuilder直接从parser读取记录
                recordBuilder, processed_count, add_size = RequestBuilder.buildRecordFromParser(parser, batch_size,request)
                
                # 如果没有处理任何记录，说明已经读取完毕
                if processed_count == 0:
                    break


                # 发送请求
                inserted = self.flushLoadRequest(request, False)
                total_inserted += inserted
            
            return total_inserted
            
        except Exception as e:
            raise Exception(f"加载记录失败: {str(e)}")
        finally:
            if 'parser' in locals():
                parser.close()

    # def getSchemas(self, searchSchemaName: str = None) -> List['TRSSchema']:
    #     """获取Schema列表"""
    #     try:
    #         path = "/api/permission.do?action=getSchemaList"
    #         params = {
    #             "searchname": searchSchemaName
    #         }
    #
    #         response = self.sendHttpRequest(
    #             path,
    #             False,
    #             False,
    #             -1,
    #             data=urllib.parse.urlencode(params).encode('utf-8'),
    #             newHeader={"Content-Type": "application/x-www-form-urlencoded"}
    #         )
    #
    #         result = GetTRSSchemaResponse()
    #         result.ParseFromString(response.content)
    #
    #         ret = []
    #         for schema in result.schemas:
    #             ret.append(TRSSchema.readFrom(schema))
    #         return ret
    #
    #     except Exception as e:
    #         raise Exception(str(e))