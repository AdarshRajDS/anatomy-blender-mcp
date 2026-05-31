param(
    [string]$Host = "127.0.0.1",
    [int]$Port = 8010
)

$env:CHATBOT_HOST = $Host
$env:CHATBOT_PORT = "$Port"

python -m uvicorn app:app --host $Host --port $Port --app-dir $PSScriptRoot
