fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "connect_core",
                "core_status",
                "check_permissions",
                "disconnect_core",
            ]),
        ),
    )
    .expect("build Airflow permissions");
}
