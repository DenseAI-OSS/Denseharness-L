import ctypes as c,os
def seccomp():
    s=c.CDLL('libseccomp.so.2')
    s.seccomp_init.restype=c.c_void_p
    ctx=c.c_void_p(s.seccomp_init(0x7fff0000))
    if not ctx:raise RuntimeError()
    for name in ('io_uring_setup io_uring_enter io_uring_register ptrace process_vm_readv process_vm_writev pidfd_getfd bpf perf_event_open mount umount2 move_mount open_tree fsopen fsmount fsconfig mount_setattr pivot_root chroot open_by_handle_at name_to_handle_at setns unshare keyctl request_key add_key userfaultfd fanotify_init kexec_load init_module creat_module delete_module finit_module reboot swapon swapoff syslog'.replace('creat_module ','').split()):
        num=s.seccomp_syscall_resolve_name(name.encode())
        if num<0 or s.seccomp_rule_add(ctx,0x50001,num,0)!=0:raise RuntimeError(name)
    fd=os.memfd_create('lab-filter')
    if s.seccomp_export_bpf(ctx,fd)!=0:raise RuntimeError()
    s.seccomp_release(ctx)
    os.lseek(fd,0,0)
    return fd
