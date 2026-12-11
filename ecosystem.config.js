module.exports = {
  apps: [
    {
      name: "CCTV-Backend",
      cwd: "/Users/ashwani/Documents/ash_vscode/CCTV_Dashboard/backend",
      script: "/Users/ashwani/Documents/ash_vscode/CCTV_Dashboard/venv/bin/python",
      args: ["-m", "uvicorn", "main:app", "--host", "localhost", "--port", "8000"],
      interpreter: "none",
      autorestart: true
    },
    {
      name: "CCTV-Frontend",
      cwd: "/Users/ashwani/Documents/ash_vscode/CCTV_Dashboard/frontend",
      script: "/Users/ashwani/Documents/ash_vscode/CCTV_Dashboard/venv/bin/python",
      args: ["-m", "http.server", "3002", "--bind", "127.0.0.1"],
      interpreter: "none",
      autorestart: true
    }
  ]
};