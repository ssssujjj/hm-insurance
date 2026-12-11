# ============================================================================
# 使用 MCP 调用工具
#
#   MCP（Model Context Protocol）是「模型 ↔ 外部能力」的标准协议：
#   把工具、资源、提示词统一封装成一个 MCP Server，客户端按协议自动发现并调用。
#
#   与上一份「默认初始化.py」的核心差别：
#     前者用 @tool 在本地手写工具函数，工具与项目代码绑死；
#     本文件用 MCP Client 从外部 Server「拉取」工具，工具不在项目里，而在 Server 进程里。
#     但对模型而言没有区别——拉回来的就是普通 LangChain Tool，
#     create_agent 照样把它们塞进 tools 列表、照样自动生成 JSON Schema 给模型。
#
#   这带来两个实际收益：
#     1) 换能力不用改代码：把 time-mcp 换成数据库 MCP、浏览器 MCP 即可
#     2) 一份 Server 可被多个 Agent / 多个语言客户端复用
#
#   运行前提：
#     1) 本机已安装 Node.js（自带 npx）——stdio 型 Server 靠它拉起子进程
#     2) 首次运行 npx 会联网下载 time-mcp 包（-y 表示跳过安装确认），之后走本地缓存
#     3) .env 里有可用的 DEEPSEEK_API_KEY
# ============================================================================

import asyncio  # 3.2 的 await 必须在协程里，协程由 asyncio.run 驱动

# 1. 加载环境变量
from dotenv import load_dotenv

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage
from langchain_mcp_adapters.client import MultiServerMCPClient

load_dotenv()


# 说明：为什么整段包在 async def main() 里？
#   a) Python 模块级不支持 await 语句（截图里的写法来自 Notebook/交互式环境，
#      直接放进 .py 文件会报 SyntaxError: 'await' outside function）
#   b) MCP 的 stdio 传输本质是「启动一个子进程 + 用 asyncio 读写它的 stdin/stdout」，
#      会话对象是异步的；在已运行的事件循环里用同步的 agent.invoke 会冲突，
#      所以调用侧也要用 await agent.ainvoke(...)
async def main():
    # 2. 初始化模型
    #    与截图的一处差异：截图写的是 "deepseek-v4-flash"，该模型名在本账号下不存在
    #    （账号可用列表只有 deepseek-flash / deepseek-v4-pro），直连会返回 400。
    #    这里沿用已验证可用的 "deepseek-flash"。
    #    extra_body 原样透传给底层 API，用于传官方 SDK 未暴露的参数；
    #    关闭 thinking 让输出更快、更稳定。
    model = init_chat_model(
        model="deepseek-flash",
        extra_body={"thinking": {"type": "disabled"}},
    )

    # 3. 定义工具，用 MCP 获取工具
    #    注意：这里「没有写任何工具函数」，工具是从 Server 侧发现的

    # 3.1. 定义 mcp client
    #      参数是一个字典：键 = 服务器名（自己起，仅用于标识/日志/按名取工具），
    #      值 = 连接配置。支持四种 transport：
    #        "stdio"           —— 本地子进程。command + args 拉起服务端（如本例 time-mcp）
    #        "streamable_http" —— 远程服务端，MCP 新版 HTTP 传输（如本例 12306-mcp）
    #        "sse"             —— 远程服务端，Server-Sent Events（旧式长连接）
    #        "websocket"       —— 远程 WebSocket
    #
    #      两种传输的配置字段完全不同，这是最容易配错的地方：
    #        stdio          需要 command + args（+ 可选 env / cwd）
    #        streamable_http 需要 url（+ 可选 headers / timeout）
    #      共同点是都要 transport 字段声明类型，缺了会被判为未知连接。
    client = MultiServerMCPClient(
        {
            # ---- 本地子进程型：本机 npx 拉起 time-mcp ----
            "time-mcp": {
                "transport": "stdio",
                # npx 的参数：-y 自动确认安装（等价于 --yes），time-mcp 是包名
                "args": [
                    "-y",
                    "time-mcp",
                ],
                # 可执行文件名。Windows 下由 PATH 解析到 npx.cmd，无需写后缀
                "command": "npx",
                # 附注：若启动时报「找不到命令 / 模块」，可补一行
                #       "cwd": "D:/ai_insurance/hm-insurance/agent-service"  指定工作目录
            },
            # ---- 远程 HTTP 型：ModelScope 托管的 12306 车票服务 ----
            # 注意 1：这个 URL 是「一次性」的。我实测截图里的地址返回
            #         HTTP 410 {"error":{"message":"Url is expired"}}，
            #         即 ModelScope 的连接地址会过期，需要到 MCP 广场对应服务页
            #         重新点「连接」获取新地址后再替换。
            # 注意 2：多数 ModelScope MCP 服务要求鉴权，若握手返回 401，
            #         加一行 headers（字段名就叫 headers，值是字典，可多个）：
            #             "headers": {"Authorization": "Bearer <你的 MODELSCOPE TOKEN>"}
            # 注意 3：该服务不可用时代码不会崩——见 3.2 的逐服务器容错。
            "12306-mcp": {
                "transport": "streamable_http",
                "url": (
                    "https://mcp.api-inference.modelscope.net/"
                    "50719920b4f24d/mcp"
                ),
            },
        }
    )

    # 3.2. 用 client 拉取 tool
    #      返回值是 list[BaseTool]，与 @tool 装饰出来的对象是同一类型。
    #
    #      关键机制（官方 docstring 原话）：A new session will be created for each tool call
    #      即：拉取时连接一次只为取「工具清单」，之后每次真正调用工具都会新建一个会话，
    #      调用结束即关闭。所以这里不需要手动开/关连接，也不存在「client 忘了 close 就泄漏」。
    #
    #      课程版只有一行：tools = await client.get_tools()
    #      ——它会把所有 Server 的工具合并返回，但只要有一个 Server 连不上，
    #        整个调用就抛 ExceptionGroup，正常的那台也一起拿不到工具。
    #        本例的 12306 地址已过期（HTTP 410 Gone），用那一行整份脚本都会挂，
    #        因此改成「按服务器逐个拉取，单个失败只跳过该服务器」。
    #      多 Server 同名工具的两种处理方式，任选其一：
    #        a) 构造 client 时加 tool_name_prefix=True，自动加前缀（time-mcp_current_time）
    #        b) 保持默认，同名工具后者覆盖前者（静默覆盖，排查困难，不推荐）
    tools = []
    for server_name in client.connections:
        try:
            server_tools = await client.get_tools(server_name=server_name)
        except Exception as exc:  # 网络不可达 / URL 过期 / 鉴权失败都兜在这里
            # asyncio 的异常常被包成 ExceptionGroup，只打印外层看不出真正原因，
            # 所以往下剥到第一个叶子异常再报，否则只会看到无信息量的 "ExceptionGroup"
            detail = exc
            while isinstance(detail, BaseExceptionGroup) and detail.exceptions:
                detail = detail.exceptions[0]
            print(f"[警告] MCP 服务 {server_name} 不可用，已跳过："
                  f"{type(detail).__name__}: {str(detail)[:120]}")
            continue
        print(f"[信息] {server_name} 提供 {len(server_tools)} 个工具")
        tools.extend(server_tools)

    if not tools:
        # 一个工具都没拿到就提前退出。否则 create_agent 会建出「无工具 Agent」，
        # 错误被推迟到模型回复时才暴露，排查成本更高
        raise RuntimeError("没有任何 MCP 工具可用，请检查 Server 配置")

    # 3.3. 打印工具清单（确认工具是否拉取成功的唯一可靠手段）
    #      name / description / args 全部来自 Server 的 tools/list 响应，不是我们写的。
    #      其中 args 是模型看到的入参 schema，名字记错或缺失会直接导致模型「不会用」这个工具。
    for tool in tools:
        print(f"工具名: {tool.name}")
        print(f"  描述: {tool.description}")
        print(f"  参数: {tool.args}")
        print()

    # 4. 定义 Agent，绑定模型与 MCP 工具
    #    与本地工具的用法完全相同：tools 直接接 list[BaseTool]
    agent = create_agent(
        model=model,
        tools=tools,
    )

    # 5. 调用 Agent
    #    用 ainvoke 而不是 invoke：当前已在事件循环内，同步调用会因嵌套事件循环失败
    #    返回的仍是完整消息链：human → ai(带 tool_calls) → tool(执行结果) → ai(最终答复)
    result = await agent.ainvoke(
        {"messages": [HumanMessage("现在北京时间几点？")]}
    )

    # 6. 用 pretty_print 输出结果（LangChain 内置的格式化打印）
    #    谁有这个方法：BaseMessage 及其子类（HumanMessage / AIMessage / ToolMessage），
    #                  以及 PromptValue、BaseModel 的输出包装。
    #    谁没有：      agent 返回的 result 是普通 dict，dict 没有 pretty_print，
    #                  所以必须对 result["messages"] 里的消息逐条调用。
    #
    #    pretty_print() 相对 print() 的三点差别：
    #      a) 自动加分隔线与标题（==== Human Message ==== / ==== Ai Message ====），
    #         一眼看清「谁说的」，多轮对话不会糊成一团
    #      b) 自动展开结构：tool_calls 会以 arguments / name / id 的缩进形式打印出来，
    #         而 print(m.content) 对工具调用消息只会输出空白（content 为空）
    #      c) 递归打印 content blocks（文本、图片、推理内容等分块），不依赖 str() 的结果
    #
    #    注意：它直接打印到 stdout，不返回字符串。要拿到文本用同族的 pretty_repr()：
    #          text = message.pretty_repr()   # 等价于 pretty_print 将要打印的内容
    #    （本机 langchain-core 1.8.5 的签名为 pretty_print(self) -> None，
    #      没有 print_fn 参数，源码就是 print(self.pretty_repr(html=is_interactive_env()))）
    for message in result["messages"]:
        message.pretty_print()

    # 只想看最终答复时的等价写法（把上面 3 行换成下面 2 行）：
    # print("=" * 60)
    # result["messages"][-1].pretty_print()


if __name__ == "__main__":
    asyncio.run(main())
