from mcp.server.fastmcp import FastMCP

#create a MCP Server
mcp = FastMCP("My First MCP Server")

#create first tools
@mcp.tool()
def add(x: int, y:int)->int:
    return x + y

@mcp.tool()
def subtract(x: int, y:int)->int:
    return x - y

@mcp.tool()
def multiply(x: int, y:int)->int:
    return x * y

@mcp.tool()
def divide(x: int, y:int)->float:
    if y == 0:
        raise ValueError("Cannot divide by zero")
    return x / y

if __name__ =="__main__":
    mcp.run()
