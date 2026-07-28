#!/usr/bin/env python3
"""
测试文件上传接口
使用方法: python test_upload.py
"""
import requests
import io

# 创建测试文件
test_file_content = b"This is a test image file content"
test_file = io.BytesIO(test_file_content)

# 准备上传
files = {
    'files': ('test.jpg', test_file, 'image/jpeg')
}

# 发送请求
url = 'http://127.0.0.1:9000/api/image/upload'
print(f"Testing upload to {url}")

try:
    response = requests.post(url, files=files)
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.text}")
    
    if response.status_code == 200:
        print("✅ Upload successful!")
    else:
        print(f"❌ Upload failed with status {response.status_code}")
        
except Exception as e:
    print(f"❌ Error: {e}")

# 测试多文件上传
print("\n" + "="*50)
print("Testing multiple file upload")
print("="*50)

test_file1 = io.BytesIO(b"File 1 content")
test_file2 = io.BytesIO(b"File 2 content")

files_multiple = [
    ('files', ('test1.jpg', test_file1, 'image/jpeg')),
    ('files', ('test2.jpg', test_file2, 'image/jpeg')),
]

try:
    response = requests.post(url, files=files_multiple)
    print(f"Status Code: {response.status_code}")
    print(f"Response: {response.text}")
    
    if response.status_code == 200:
        print("✅ Multiple file upload successful!")
    else:
        print(f"❌ Multiple file upload failed with status {response.status_code}")
        
except Exception as e:
    print(f"❌ Error: {e}")
