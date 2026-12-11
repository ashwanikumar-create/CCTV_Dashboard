module.exports = {
  apps: [
    {
      name: "CCTV-Backend",
      cwd: "C:\\Users\\Administrator\\Desktop\\CCTV_Dashboard\\backend",
      script: "C:\\Users\\Administrator\\Desktop\\CCTV_Dashboard\\venv\\Scripts\\python.exe",
      args: ["-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"],
      interpreter: "none",
      autorestart: true
    },
    {
      name: "CCTV-Frontend",
      cwd: "C:\\Users\\Administrator\\Desktop\\CCTV_Dashboard\\frontend",
      script: "C:\\Users\\Administrator\\Desktop\\CCTV_Dashboard\\venv\\Scripts\\python.exe",
      args: ["-m", "http.server", "3002", "--bind", "0.0.0.0"],
      interpreter: "none",
      autorestart: true
    }
  ]
};