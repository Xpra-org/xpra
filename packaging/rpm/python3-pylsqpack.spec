%define _disable_source_fetch 0
%if "%{getenv:PYTHON3}" == ""
%global python3 python3
%global py3rpmname python3
%else
%global python3 %{getenv:PYTHON3}
%global py3rpmname %(echo %{python3} | sed 's/t$/-freethreading/')
%undefine __pythondist_requires
%undefine __python_requires
%define python3_sitearch %(%{python3} -Ic "from sysconfig import get_path; print(get_path('platlib').replace('/usr/local/', '/usr/'))" 2> /dev/null)
%endif

Name:           %{py3rpmname}-pylsqpack
Version:        1.2.0
Release:        1%{?dist}
Summary:        pylsqpack is a wrapper around the ls-qpack library
Group:          Development/Languages
License:        MIT
URL:            https://github.com/aiortc/pylsqpack
Source0:        https://files.pythonhosted.org/packages/source/p/pylsqpack/pylsqpack-%{version}.tar.gz
Patch0:         pylsqpack-licensenonsense.patch
BuildRoot:      %{_tmppath}/%{name}-%{version}-%{release}-root-%(%{__id_u} -n)
BuildRequires:  %{py3rpmname}-devel
BuildRequires:  %{py3rpmname}-setuptools
BuildRequires:  %{py3rpmname}-wheel
BuildRequires:  gcc
Requires:       %{py3rpmname}
# vendor/ls-qpack (lsqpack.h LSQPACK_*_VERSION), xxhash is unversioned:
Provides:       bundled(ls-qpack) = 2.7.0
Provides:       bundled(xxhash)

%description
It provides Python Decoder and Encoder objects
to read or write HTTP/3 headers compressed with QPACK.


%prep
sha256=`sha256sum %{SOURCE0} | awk '{print $1}'`
if [ "${sha256}" != "16945d3fe71776ef52be8bb199307738ced6d1200dcfba7699167abbff2f316d" ]; then
	echo "invalid checksum for %{SOURCE0}"
	exit 1
fi
%setup -q -n pylsqpack-%{version}
%patch -P 0 -p1

%build
%{python3} setup.py build


%install
rm -rf $RPM_BUILD_ROOT
%{python3} setup.py install -O1 --skip-build --root $RPM_BUILD_ROOT
# RHEL stream setuptools bug?
rm -fr %{buildroot}%{python3_sitearch}/UNKNOWN-*.egg-info


%clean
rm -rf $RPM_BUILD_ROOT


%files
%defattr(-,root,root,-)
%doc PKG-INFO
%{python3_sitearch}/pylsqpack*


%changelog
* Sat Dec 19 2026 Antoine Martin <antoine@xpra.org> - 1.2.0-1
- new upstream release

* Tue Nov 24 2026 Antoine Martin <antoine@xpra.org> - 1.1.3-1
- new upstream release

* Mon Nov 23 2026 Antoine Martin <antoine@xpra.org> - 1.1.2-1
- new upstream release

* Thu Nov 12 2026 Antoine Martin <antoine@xpra.org> - 1.1.1-1
- new upstream release

* Wed Nov 11 2026 Antoine Martin <antoine@xpra.org> - 1.1.0-1
- new upstream release

* Thu Oct 15 2026 Antoine Martin <antoine@xpra.org> - 1.0.0-2
- declare the bundled ls-qpack and xxhash

* Thu Oct 15 2026 Antoine Martin <antoine@xpra.org> - 1.0.0-1
- new upstream release

* Fri May 08 2026 Antoine Martin <antoine@xpra.org> - 0.3.24-1
- new upstream release

* Tue Oct 14 2025 Antoine Martin <antoine@xpra.org> - 0.3.23-1
- new upstream release

* Thu Feb 06 2025 Antoine Martin <antoine@xpra.org> - 0.3.19-1
- new upstream release

* Sun Nov 12 2023 Antoine Martin <antoine@xpra.org> - 0.3.18-1
- new upstream release

* Tue Jun 06 2023 Antoine Martin <antoine@xpra.org> - 0.3.17-1
- new upstream release

* Mon Oct 24 2022 Antoine Martin <antoine@xpra.org> - 0.3.16-1
- initial packaging
