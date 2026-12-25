# This file is part of Xpra.
# Copyright (C) 2016 Antoine Martin <antoine@xpra.org>
# Xpra is released under the terms of the GNU GPL v2, or, at your option, any
# later version. See the file COPYING for details.

#cython: boundscheck=False, wraparound=False

import socket as pysocket
import os
from libc.errno cimport errno       # pylint: disable=syntax-error
from libc.string cimport memset   # pylint: disable=syntax-error


cdef extern from "unistd.h":
    int close(int fd)

cdef extern from "fcntl.h":
    int O_RDONLY
    int open(const char *pathname, int flags)

cdef extern from "sys/ioctl.h":
    int ioctl(int fd, unsigned long request, ...)

cdef extern from "sys/socket.h":
    int AF_VSOCK
    int SOCK_DGRAM
    int SOCK_STREAM
    cdef struct sockaddr:
        pass
    ctypedef int socklen_t
    int socket(int socket_family, int socket_type, int protocol)
    int bind(int sockfd, const sockaddr *addr, socklen_t addrlen)
    int getsockname(int sockfd, sockaddr *addr, socklen_t *addrlen)
    int accept(int sockfd, sockaddr *addr, socklen_t *addrlen)
    int connect(int sockfd, const sockaddr *addr, socklen_t addrlen)


cdef extern from "linux/vm_sockets.h":
    unsigned long IOCTL_VM_SOCKETS_GET_LOCAL_CID

    unsigned int VMADDR_CID_ANY
    unsigned int VMADDR_CID_HYPERVISOR
    unsigned int VMADDR_CID_HOST
    unsigned int VMADDR_PORT_ANY


    unsigned int SO_VM_SOCKETS_BUFFER_SIZE
    unsigned int SO_VM_SOCKETS_BUFFER_MIN_SIZE
    unsigned int SO_VM_SOCKETS_BUFFER_MAX_SIZE
    unsigned int SO_VM_SOCKETS_PEER_HOST_VM_ID
    unsigned int SO_VM_SOCKETS_TRUSTED
    unsigned int SO_VM_SOCKETS_CONNECT_TIMEOUT
    unsigned int SO_VM_SOCKETS_NONBLOCK_TXRX

    ctypedef unsigned short __kernel_sa_family_t
    cdef struct sockaddr_vm:
        __kernel_sa_family_t svm_family
        unsigned short svm_reserved1
        unsigned int svm_port
        unsigned int svm_cid

CID_ANY = VMADDR_CID_ANY
CID_HYPERVISOR = VMADDR_CID_HYPERVISOR
CID_HOST = VMADDR_CID_HOST
PORT_ANY = VMADDR_PORT_ANY

CID_TYPES = {
             CID_ANY        : "ANY",
             CID_HYPERVISOR : "HYPERVISOR",
             CID_HOST       : "HOST",
             }
STR_TO_CID = {
              "ANY"         : CID_ANY,
              "HYPERVISOR"  : CID_HYPERVISOR,
              "HOST"        : CID_HOST,
              }

SOCK_TYPES = {
              SOCK_STREAM   : "STREAM",
              SOCK_DGRAM    : "DGRAM",
              }


def get_local_cid(int fd=-1) -> int:
    cdef int vsockfd = fd
    cdef bint close_fd = False
    cdef unsigned int cid = 0
    cdef int err

    if vsockfd < 0:
        vsockfd = open(b"/dev/vsock", O_RDONLY)
        if vsockfd < 0:
            err = errno
            raise OSError(err, os.strerror(err), "/dev/vsock")
        close_fd = True

    try:
        if ioctl(vsockfd, IOCTL_VM_SOCKETS_GET_LOCAL_CID, &cid) < 0:
            err = errno
            raise OSError(err, os.strerror(err))
        return cid
    except OSError as e:
        from xpra.log import Logger
        log = Logger("network", "vsock")
        log(f"ioctl({vsockfd}, IOCTL_VM_SOCKETS_GET_LOCAL_CID)", exc_info=True)
        log.error("Error: unable to get local cid")
        log.estr(e)
        return -1
    finally:
        if close_fd:
            close(vsockfd)


def bind_vsocket(sock_type=SOCK_STREAM, cid=VMADDR_CID_HOST, port=VMADDR_PORT_ANY):
    from xpra.log import Logger
    log = Logger("network", "vsock")
    log("server_socket(%s)", (SOCK_TYPES.get(sock_type, sock_type), CID_TYPES.get(cid, cid), port))
    assert sock_type in (SOCK_STREAM, SOCK_DGRAM), "invalid socket type %s" % sock_type
    #assert cid in (VMADDR_CID_ANY, VMADDR_CID_HYPERVISOR, VMADDR_CID_HOST), "invalid cid %s" % cid
    assert port == VMADDR_PORT_ANY or (0 < port < 65536)
    log("socket(AF_VSOCK, %s, 0)", SOCK_TYPES.get(sock_type, sock_type))
    cdef int sockfd = socket(AF_VSOCK, sock_type, 0)
    log("socket(..)=%i", sockfd)
    if sockfd<0:
        raise RuntimeError("AF_VSOCK not supported")
    cdef sockaddr_vm vmsock
    memset(&vmsock, 0, sizeof(sockaddr_vm))
    vmsock.svm_family = AF_VSOCK
    vmsock.svm_cid = cid    #VMADDR_CID_HOST
    vmsock.svm_port = port

    cdef int err = 0
    if bind(sockfd, <sockaddr*> &vmsock, sizeof(sockaddr_vm)):
        err = errno
        close(sockfd)
        raise OSError(err, f"failed to bind to vsock {cid}:{port}: {os.strerror(err)}")

    cdef socklen_t socklen = sizeof(sockaddr_vm)
    if getsockname(sockfd, <sockaddr *> &vmsock, &socklen):
        close(sockfd)
        raise RuntimeError("getsockname failed")
    log("cid=%s, port=%i", CID_TYPES.get(vmsock.svm_cid, vmsock.svm_cid), vmsock.svm_port)
    return VSocket(sockfd, sock_type)

class VSocket:
    def __init__(self, sockfd, sock_type=SOCK_STREAM):
        # this takes ownership of `sockfd`, so that `close()` really closes it:
        # (`fromfd` would duplicate it)
        self.sockfd = sockfd
        self.sock = pysocket.socket(AF_VSOCK, sock_type, 0, sockfd)
        self.address = None

    def __getattr__(self, attr):
        return getattr(self.sock, attr)

    def accept(self):
        cdef sockaddr_vm vmsock
        cdef socklen_t socklen = sizeof(sockaddr_vm)
        memset(&vmsock, 0, socklen)
        # `fileno()` is negative once the socket is closed:
        cdef int fd = accept(self.sock.fileno(), <sockaddr*> &vmsock, &socklen)
        cdef int err = errno
        if fd<0:
            raise OSError(err, f"vsock accept failed: {os.strerror(err)}")
        self.address = (vmsock.svm_cid, vmsock.svm_port)
        return VSocket(fd), self.address

    def getsockname(self):
        return self.address

    def __repr__(self):
        return "VSocket(%s)" % self.sockfd


def connect_vsocket(sock_type=SOCK_STREAM, cid=VMADDR_CID_ANY, port=VMADDR_PORT_ANY):
    from xpra.log import Logger
    log = Logger("network")
    log("connect_vsocket(%s)", (cid, port, sock_type))
    assert sock_type in (SOCK_STREAM, SOCK_DGRAM), "invalid socket type %s" % sock_type
    #assert cid in (VMADDR_CID_ANY, VMADDR_CID_HYPERVISOR, VMADDR_CID_HOST), "invalid cid %s" % cid
    assert port == VMADDR_PORT_ANY or (0 < port < 65536)
    log("socket(%i, %i, 0)", AF_VSOCK, sock_type)
    cdef int sockfd = socket(AF_VSOCK, sock_type, 0)
    log("socket(AF_VSOCK, SOCK_DGRAM, 0)=%i", sockfd)
    if sockfd<0:
        raise RuntimeError("AF_VSOCK not supported")

    cdef sockaddr_vm vmsock
    memset(&vmsock, 0, sizeof(sockaddr_vm))
    vmsock.svm_family = AF_VSOCK
    vmsock.svm_cid = cid
    vmsock.svm_port = port

    cdef int err = 0
    if connect(sockfd, <sockaddr *> &vmsock, sizeof(sockaddr_vm)):
        err = errno
        close(sockfd)
        raise OSError(err, f"failed to connect to vsock {cid}:{port}: {os.strerror(err)}")

    return VSocket(sockfd, sock_type)
