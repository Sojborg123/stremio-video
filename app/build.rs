fn main() {
    // The icon Explorer shows. Made with: echo 1 ICON "logo.ico" > logo.rc && windres logo.rc -O coff -o logo.o
    println!("cargo::rustc-link-arg-bins={}/logo/logo.o", env!("CARGO_MANIFEST_DIR"));
    println!("cargo::rerun-if-changed=logo/logo.o");
}
