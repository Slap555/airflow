fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "connect_core",
                "core_status",
                "check_permissions",
                "disconnect_core",
                "settings_set",
                "key_set",
                "models_list",
            ]),
        ),
    )
    .expect("build Airflow permissions");
}
