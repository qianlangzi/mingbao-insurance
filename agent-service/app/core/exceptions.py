# 迁移自课程 app/core/exceptions.py，增加实例消息与状态码。
class ApplicationError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "BUSINESS_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
