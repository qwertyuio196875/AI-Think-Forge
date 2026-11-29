"""ThinkForge 后端应用包。

分层：包含 api（HTTP 边界）、db（SQLite 访问）、models（Pydantic 数据结构）、
providers（模型客户端接缝）、grilling / retrieval / generation（业务管线）、
security（安全策略）。
"""
