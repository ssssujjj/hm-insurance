from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.tools import tool
# 1. 加载环境变量
from dotenv import load_dotenv
load_dotenv()

# ============================================================================
# 2. 定义工具，描述工具
#   LangChain 提供三种「描述方式」，本质都在做同一件事：
#   把「工具叫什么、做什么、需要哪些参数」翻译成一份 JSON Schema 交给模型，
#   模型据此判断要不要调用、该怎么填参数。三种写法产出的工具完全等价。
#
#   方式一：tool 装饰器的属性描述 —— 名字与 description 显式写在装饰器里
#   方式二：文档注释描述           —— @tool 从函数 docstring 提取说明与参数含义（当前启用）
#   方式三：BaseModel 描述         —— 用 Pydantic 模型精确约束入参，可做枚举、默认值、校验
#
#   三者是「同一功能的三种写法」，同时在文件里启用会出现三个同名同义的工具，
#   既干扰模型选择，也让 agent 的 tools 列表变得可疑。因此只保留方式二启用，
#   方式一、方式三仅作写法参考，已整体注释。
# ============================================================================

# ---- 方式一：tool 装饰器的属性描述（已注释） --------------------------------
# 特点：第一个位置参数就是工具名，description 是装饰器关键字参数
#       适合「函数体很短、不想写 docstring」的场景，但描述与代码分离，改一处要记得改两处
# 说明：装饰器语法要求它紧贴函数定义，所以注释时连 @tool 一起注释，否则会漏掉装饰
#
# @tool("square_root", description="计算数字x的平方根")
# def tool1(x: float) -> float:
#     return x ** 0.5

# ---- 方式二：文档注释描述（当前启用） --------------------------------------
# 特点：工具名自动取函数名 get_weather，描述自动取 docstring 首段
#       Args 段落会被解析成每个参数的说明，写清楚后模型填参更准
# 实测的入参 schema：location 必填；units 默认 celsius；include_forecast 默认 False
@tool
def get_weather(location: str, units: str = "celsius", include_forecast: bool = False) -> str:
    """
    获取当前天气和可选的天气预报。
    Args:
        location: 城市名称或坐标
        units: 温度单位，可选值['celsius', 'fahrenheit']
        include_forecast: 包括天气预报吗
    """
    # 固定假数据，模拟真实接口的返回；unit[0].upper() 取 'C' / 'F'
    temp = 22 if units == "celsius" else 72
    result = f"Current weather in {location}: {temp} degrees {units[0].upper()}"
    if include_forecast:
        result += "\nNext 5 days: Sunny"
    return result

# ---- 方式三：BaseModel 描述（已注释） --------------------------------------
# 特点：把入参单独定义成一个 Pydantic 模型，能力比前两种强：
#   a) Literal 把 units 限定为枚举，模型填 kelvin 会被直接拦下（实测 ValidationError）
#   b) Field(description=...) 与函数体解耦，参数说明可以写得非常细
#   c) 可复用：同一个入参模型能给多个工具共用
# 代价：多一个类、代码更长；参数简单时属于过度设计
# 注意：函数签名仍需保留真实参数（LangChain 用它执行函数），模型只负责「校验与描述」
#
# from typing import Literal          # 启用本段时，取消这 4 行导入的注释
# from pydantic import BaseModel, Field
# from langchain.tools import tool
#
# # 例如一个查询天气的工具
# class WeatherInput(BaseModel):
#     """查询天气的入参结构"""
#     location: str = Field(description="城市名称或坐标")
#     units: Literal["celsius", "fahrenheit"] = Field(
#         default="celsius", description="温度单位，可选值['celsius', 'fahrenheit']"
#     )
#     include_forecast: bool = Field(default=False, description="包括天气预报吗")
#
#
# @tool(args_schema=WeatherInput)
# def get_weather_with_schema(
#     location: str, units: str = "celsius", include_forecast: bool = False
# ) -> str:
#     """获取当前天气和可选的天气预报。"""
#     temp = 22 if units == "celsius" else 72
#     result = f"Current weather in {location}: {temp} degrees {units[0].upper()}"
#     if include_forecast:
#         result += "\nNext 5 days: Sunny"
#     return result

# 3. 定义模型, 默认初始化, 只传名字即可, 也可以加上模型自身的参数
model = init_chat_model(
    "deepseek-flash",
    temperature=1,
)

# 4. 定义Agent, 绑定模型和工具
agent = create_agent(
    model = model,
    tools=[get_weather]
)

# 5. 调用Agent（已注释：会额外产生一次 API 调用，与第三部分的流式演示重复；
#    需要单独看工具调用效果时，取消下面 5 行的注释即可）
# result = agent.invoke({
#     "messages": [{"role": "user", "content": "北京天气"}]
# })
# print(result["messages"][-1].content)


# ============================================================================
# 第二部分：结构化输出（Structured Output）
#   目标：让模型不再返回自由文本，而是返回一个「字段固定、类型明确」的对象
#   手段：用 Pydantic 定义目标结构，再用 with_structured_output 与模型绑定
#   说明：定义部分保持启用（不产生调用、无费用），仅「调用 + 打印」已注释，
#         避免每次运行都多花一次请求；需要看效果时取消最后 5 行注释即可
# ============================================================================

# 3. 导入 LangChain 的消息类型
#    LangChain 把对话里的每一条消息都建模成对象，最终会被翻译成模型 API 的 role 字段：
#      SystemMessage —— 系统消息，设定人设 / 规则 / 输出要求，对应 role="system"
#                       通常放在列表第一条，且只出现一次
#      HumanMessage  —— 用户消息，对应 role="user"，代表"人说的话"
#      AIMessage     —— 模型消息，对应 role="assistant"，代表"模型说的话"；
#                       若模型决定调用工具，它还会带 tool_calls 字段（第一部分就是这种情况）
#      ToolMessage   —— 工具结果消息，对应 role="tool"，代表"工具执行后的返回值"；
#                       必须带 tool_call_id，才能与当初的调用请求配对（本次没用到，仅说明）
#    补充：也可以直接传字典（如第一部分 {"role": "user", "content": ...}），
#          LangChain 会自动转换成对应的消息对象，两种写法等价
from langchain.messages import HumanMessage, SystemMessage, AIMessage

# 2. 初始化模型 init_chat_model
#    注意：这里重新赋值 model，不会影响第一部分已经建好的 agent——
#    create_agent 在构造时已经持有了模型对象的引用，与变量名无关
model = init_chat_model(
    model="deepseek-flash",
    # extra_body 会原样透传给底层 API，用于传递官方 SDK 没有暴露的参数
    # 这里关闭思考模式（thinking），让输出更稳定、更快
    extra_body={
        "thinking": {
            "type": "disabled"
        }
    }
)

# 3. 定义 BaseModel 类，用来约束模型的输出，同时封装模型要输出的数据
#    这个类同时干三件事：
#      a) 声明字段名与类型 —— 决定模型必须输出哪些字段、每个字段是什么类型
#      b) Field(description=...) —— 这是写给「模型」看的字段说明，不是给人看的注释，
#         描述越具体，模型填写得越准确（可直接写中文）
#      c) 调用后拿到的就是该类的实例，可以直接 .name / .vibe 访问，无需自己解析 JSON
from pydantic import BaseModel, Field


class CapitalInfo(BaseModel):
    name: str = Field(description="首都的名字")
    Location: str = Field(description="The Location of the capital")
    vibe: str = Field(description="The Vibe of the capital")
    economy: str = Field(description="The economy source of the capital")


# 4. 将 BaseModel 类与模型绑定，要求输出结构化结果
#    实现原理（三步）：
#      ① LangChain 把 CapitalInfo 转成一份 JSON Schema
#      ② 以「工具 / 函数定义」的形式随请求发给模型，要求模型以调用该函数的方式作答
#      ③ 拿到模型返回的参数后，反序列化成 CapitalInfo 实例返回
#    因此 with_structured_output 依赖模型支持 function calling / tool calling
model_with_structured_output = model.with_structured_output(schema=CapitalInfo)

# 5. 调用模型（已注释：与第三部分演示重复，取消注释即可单独验证结构化输出）
#    注意：结构化输出时传入的是「消息列表」，这里用 HumanMessage 对象而非字典
# response = model_with_structured_output.invoke([
#     HumanMessage("你是科幻小说作家，帮我创造月球首都城市背景。"),
# ])
# print(type(response))  # <class '__main__.CapitalInfo'>
# print(response)


# ============================================================================
# 第三部分：流式输出（Streaming）
#   invoke 与 stream_events 的区别：
#     invoke        —— 等模型全部生成完，一次性返回完整结果（阻塞，延迟高、无中间反馈）
#     stream_events —— 模型每生成一小段就推送一次，边生成边打印（增量，首字延迟低）
#   前置条件：直接复用第一部分构建好的 agent
# ============================================================================

# 6.流式调用，第一个参数是Dict，第二个参数是version
#   参数 1：输入，与 invoke 结构相同，仍是 {"messages": [...]}
#   参数 2：version="v3"，指定事件流协议版本；v1/v2 为旧协议，v3 为「消息级」新协议
#          注意：v3 目前是实验性协议，运行时会打印 LangChainBetaWarning，
#          课程练习可直接使用；生产环境需留意后续版本是否调整
stream = agent.stream_events(
    {"messages": [HumanMessage("你好。你是谁？")]},
    version="v3"
)

# stream 的类型是 GraphRunStream，它不是普通迭代器，而是按类别暴露多条流：
#   stream.messages   —— 模型消息流（本例使用）
#   stream.tool_calls —— 工具调用事件流
#   stream.values     —— 每个节点执行后的完整状态
#   stream.output     —— 最终输出
# 遍历是「消息 → 文本块」两级结构：
#   外层 message：一条消息（如 AIMessage）
#   内层 chunk  ：该消息的一个片段（token 级），因此能实现打字机效果
for message in stream.messages:
    for chunk in message.text:
        # end=""    不换行，让片段接在同一行，拼成完整句子
        # flush=True 立即冲刷输出缓冲区，否则终端会攒一批才显示，看不出"流"的效果
        print(chunk, end="", flush=True)
