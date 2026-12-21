%define _disable_source_fetch 0
%define __python_requires %{nil}
%define __pythondist_requires %{nil}
Autoreq: 0

%if "%{getenv:PYTHON3}" == ""
%global python3 python3
%global py3rpmname python3
%else
%global python3 %{getenv:PYTHON3}
%global py3rpmname %(echo %{python3} | sed 's/t$/-freethreading/')
%endif
%define python3_sitelib %(%{python3} -Ic "from sysconfig import get_path; print(get_path('purelib').replace('/usr/local/', '/usr/'))" 2> /dev/null)

Name:           %{py3rpmname}-aioquic
Version:        1.10.0
Release:        1%{?dist}
Summary:        aioquic is a library for the QUIC network protocol in Python
Group:          Development/Languages
License:        BSD-3-Clause
URL:            https://github.com/aiortc/aioquic
Source0:        https://files.pythonhosted.org/packages/source/a/aioquic/aioquic-%{version}.tar.gz
Patch0:         aioquic-licensenonsense.patch
BuildRoot:      %{_tmppath}/%{name}-%{version}-%{release}-root-%(%{__id_u} -n)
BuildArch:      noarch
BuildRequires:  %{py3rpmname}-devel
BuildRequires:  %{py3rpmname}-setuptools
BuildRequires:  %{py3rpmname}-wheel
BuildRequires:  %{py3rpmname}-pip
Requires:       %{py3rpmname} >= 3.10
Requires:       %{py3rpmname}-cryptography >= 48.0.0
Requires:       %{py3rpmname}-certifi
Requires:       %{py3rpmname}-pyOpenSSL >= 24
Requires:       %{py3rpmname}-pylsqpack >= 1.1.1
Requires:       %{py3rpmname}-pylsqpack < 2.0.0
Requires:       %{py3rpmname}-service-identity >= 24.1.0
Recommends:     %{py3rpmname}-uvloop

%description
It features a minimal TLS 1.3 implementation, a QUIC stack and an HTTP/3 stack.

QUIC was standardised in RFC 9000 and HTTP/3 in RFC 9114.
aioquic is regularly tested for interoperability against other QUIC implementations.

It provides Python Decoder and Encoder objects
to read or write HTTP/3 headers compressed with QPACK.

%prep
sha256=`sha256sum %{SOURCE0} | awk '{print $1}'`
if [ "${sha256}" != "3a97a3e71662b101adb21f1c84ac7a26c007ebfd21e173e1ee4390c2509c570b" ]; then
	echo "invalid checksum for %{SOURCE0}"
	exit 1
fi
%setup -q -n aioquic-%{version}
%patch -P 0 -p1


%build
%{python3} -m pip wheel . --no-deps


%install
rm -rf $RPM_BUILD_ROOT
%{python3} -m pip install . --no-deps --root $RPM_BUILD_ROOT


%clean
rm -rf $RPM_BUILD_ROOT


%files
%defattr(-,root,root,-)
%doc PKG-INFO
%{python3_sitelib}/aioquic*


%changelog
* Mon Dec 21 2026 Antoine Martin <antoine@xpra.org> - 1.10.0-1
- new upstream release
- now pure-python: noarch, built with pip

* Tue Dec 15 2026 Antoine Martin <antoine@xpra.org> - 1.9.3-1
- new upstream release

* Tue Dec 01 2026 Antoine Martin <antoine@xpra.org> - 1.9.2-1
- new upstream release

* Mon Nov 23 2026 Antoine Martin <antoine@xpra.org> - 1.9.1-1
- new upstream release

* Sun Oct 18 2026 Antoine Martin <antoine@xpra.org> - 1.7.0-1
- new upstream release

* Thu Oct 15 2026 Antoine Martin <antoine@xpra.org> - 1.6.1-1
- new upstream release

* Tue Oct 14 2025 Antoine Martin <antoine@xpra.org> - 1.3.0-1
- new upstream release

* Fri Jul 12 2024 Antoine Martin <antoine@xpra.org> - 1.2.0-1
- new upstream release

* Fri Jun 21 2024 Antoine Martin <antoine@xpra.org> - 1.1.0-1
- new upstream release

* Thu Mar 14 2024 Antoine Martin <antoine@xpra.org> - 1.0.0-1
- new upstream release

* Wed Jan 10 2024 Antoine Martin <antoine@xpra.org> - 0.9.25-1
- new upstream release

* Fri Dec 29 2023 Antoine Martin <antoine@xpra.org> - 0.9.24-1
- new upstream release

* Sun Nov 12 2023 Antoine Martin <antoine@xpra.org> - 0.9.22-1
- new upstream release

* Wed Jul 12 2023 Antoine Martin <antoine@xpra.org> - 0.9.21-1
- initial packaging

* Mon Oct 24 2022 Antoine Martin <antoine@xpra.org> - 0.9.20-1
- initial packaging
