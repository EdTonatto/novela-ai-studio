#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use serde::Serialize;
use std::{fs::{self, File, OpenOptions}, net::TcpListener, path::PathBuf, process::{Child, Command, Stdio}, sync::Mutex, time::{Duration, Instant}};
use fs2::FileExt;
use tauri::{Manager, RunEvent, State};

#[derive(Clone, Serialize)]
struct BackendConfig {
    base_url: String,
    session: String,
    managed: bool,
    error: Option<String>,
    log_path: String,
}
struct BackendState {
    config: BackendConfig,
    child: Mutex<Option<Child>>,
    stop_file: Option<PathBuf>,
    _lock: Option<File>,
}
impl BackendState {
    fn development() -> Self {
        Self {config: BackendConfig {base_url:"http://127.0.0.1:8765".into(),session:String::new(),managed:false,error:None,log_path:String::new()},child:Mutex::new(None),stop_file:None,_lock:None}
    }
    fn failed(error:String, log_path:String) -> Self {
        Self {config:BackendConfig{base_url:String::new(),session:String::new(),managed:true,error:Some(error),log_path},child:Mutex::new(None),stop_file:None,_lock:None}
    }
    fn stop(&self) {
        if let Ok(mut guard)=self.child.lock() {
            if let Some(mut child)=guard.take() {
                if let Some(path)=&self.stop_file {let _=fs::write(path,b"stop");}
                let deadline=Instant::now()+Duration::from_secs(20);
                loop {
                    if matches!(child.try_wait(),Ok(Some(_))) {break;}
                    if Instant::now()>=deadline {
                        #[cfg(windows)]
                        {
                            use std::os::windows::process::CommandExt;
                            // Kill only our own child process tree if graceful shutdown times out.
                            let _=Command::new("taskkill.exe").args(["/PID",&child.id().to_string(),"/T","/F"]).creation_flags(0x08000000).output();
                        }
                        let _=child.kill();let _=child.wait();break;
                    }
                    std::thread::sleep(Duration::from_millis(150));
                }
                if let Some(path)=&self.stop_file {let _=fs::remove_file(path);}
            }
        }
    }
}

#[tauri::command]
fn backend_config(state: State<'_, BackendState>) -> BackendConfig {
    let mut cfg=state.config.clone();
    if let Ok(mut child)=state.child.lock() {
        if let Some(ref mut p)=*child {
            if matches!(p.try_wait(),Ok(Some(_))) {
                cfg.error=Some("O backend local encerrou inesperadamente. Consulte o log e reinicie o Studio.".into());
            }
        }
    }
    cfg
}

fn start_backend(app:&tauri::App) -> Result<BackendState,String> {
    let root=app.path().home_dir().map_err(|e|e.to_string())?.join(".novela-ai");
    fs::create_dir_all(&root).map_err(|e|e.to_string())?;
    let lock=OpenOptions::new().read(true).write(true).create(true).open(root.join("desktop.lock")).map_err(|e|e.to_string())?;
    lock.try_lock_exclusive().map_err(|_|"O Novela AI Studio já está aberto. Feche a outra instância antes de continuar.".to_string())?;
    let log_dir=root.join("logs");fs::create_dir_all(&log_dir).map_err(|e|e.to_string())?;
    let log_path=log_dir.join("backend.log");
    let stdout=File::create(&log_path).map_err(|e|e.to_string())?;
    let stderr=stdout.try_clone().map_err(|e|e.to_string())?;
    let resource=app.path().resource_dir().map_err(|e|e.to_string())?;
    let binary=resource.join("backend").join(if cfg!(windows) {"novela-backend.exe"} else {"novela-backend"});
    if !binary.is_file() {return Err(format!("Backend empacotado ausente: {}",binary.display()));}
    let listener=TcpListener::bind(("127.0.0.1",0)).map_err(|e|e.to_string())?;
    let port=listener.local_addr().map_err(|e|e.to_string())?.port();
    let session=uuid::Uuid::new_v4().to_string()+&uuid::Uuid::new_v4().to_string();
    let stop_file=log_dir.join(format!("stop-{}.flag",uuid::Uuid::new_v4()));
    let mut cmd=Command::new(binary);
    cmd.current_dir(&root)
        .env("NOVELA_PORT",port.to_string())
        .env("NOVELA_DESKTOP_SESSION",&session)
        .env("NOVELA_SHUTDOWN_FILE",&stop_file)
        .env("NOVELA_PARENT_PID",std::process::id().to_string())
        .stdin(Stdio::null()).stdout(Stdio::from(stdout)).stderr(Stdio::from(stderr));
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    drop(listener);
    let child=cmd.spawn().map_err(|e|format!("Falha ao iniciar backend local: {e}"))?;
    Ok(BackendState {config:BackendConfig{base_url:format!("http://127.0.0.1:{port}"),session,managed:true,error:None,log_path:log_path.to_string_lossy().into_owned()},child:Mutex::new(Some(child)),stop_file:Some(stop_file),_lock:Some(lock)})
}

fn main() {
    let app=tauri::Builder::default()
        .setup(|app| {
            let state=if cfg!(debug_assertions) {BackendState::development()} else {
                start_backend(app).unwrap_or_else(|err|BackendState::failed(err,app.path().home_dir().map(|p|p.join(".novela-ai/logs/backend.log").to_string_lossy().into_owned()).unwrap_or_default()))
            };
            app.manage(state);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![backend_config])
        .build(tauri::generate_context!())
        .expect("Erro ao iniciar Novela AI Studio");
    app.run(|handle,event| {
        if let RunEvent::Exit=event {
            if let Some(state)=handle.try_state::<BackendState>() {state.stop();}
        }
    });
}
