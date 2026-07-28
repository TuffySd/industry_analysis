import os
import pathlib
import sys

from pydantic import ValidationError

from library.config import Config
from conf.model_config import logger
from schemas.stocks import StockDataset

APP_ROOT = pathlib.Path(__file__).parent.parent.resolve()
APP_RESOURCE = APP_ROOT / 'resource'

# 读取配置文件
CONFIG_PATH = os.getenv('APP_CONFIG', None)
if CONFIG_PATH is None:
    CONFIG_PATH = APP_ROOT / 'conf/config.toml'
else:
    CONFIG_PATH = pathlib.Path(CONFIG_PATH).resolve()
CONFIG = Config(CONFIG_PATH)
logger.info('读取配置文件成功: APP_CONFIG={%s}', CONFIG_PATH)

# # 读取股票文件
# with open(APP_RESOURCE / 'stocks.json', 'r', encoding='utf-8') as f:
#     content = f.read()
#     try:
#         stock_dataset = StockDataset.model_validate_json(content)
#     except ValidationError:
#         logger.exception('解析股票JSON文件失败')
#         sys.exit(-1)
