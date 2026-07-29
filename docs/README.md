# 项目讲解材料索引

本目录中的 Owner 材料面向第一次接触 `industry_analysis` 和存储行业报告 pipeline 的读者。

| 材料 | 用途 |
|---|---|
| [project-owner-guide.docx](project-owner-guide.docx) | 正式讲解手册，适合评审、宣讲和发送给协作方 |
| [project-owner-guide.md](project-owner-guide.md) | 可检索、便于版本维护的手册源稿 |
| [industry-analysis-pipeline-long.png](industry-analysis-pipeline-long.png) | 1600×7200 高清纵向流程长图，适合群内发送和页面展示 |
| [industry-analysis-pipeline-long.svg](industry-analysis-pipeline-long.svg) | 可编辑、无损缩放的长图源文件 |
| [build_owner_materials.py](build_owner_materials.py) | DOCX、SVG、PNG 的可复现生成脚本 |
| [storage-industry-analysis-skill-engineering-plan.md](storage-industry-analysis-skill-engineering-plan.md) | 面向研发的完整工程方案 |

推荐讲解顺序：先用长图建立全局认识，再用 Word 手册讲清产物、代码位置、Owner 运行手册和产品化边界。

重新生成交付文件：

```bash
./.venv/bin/python docs/build_owner_materials.py
```

