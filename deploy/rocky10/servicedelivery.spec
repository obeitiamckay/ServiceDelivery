Name:           servicedelivery
Version:        0.1.0
Release:        1%{?dist}
Summary:        ServiceDelivery Enterprise ITSM Platform for Rocky Linux 10

License:        MIT
URL:            https://github.com/obeitiamckay/ServiceDelivery
BuildArch:      noarch

Requires:       python3.12
Requires:       nginx
Requires:       postgresql17-server
Requires:       policycoreutils-python-utils
Requires:       git

%description
Mesa de servicio empresarial (ITSM) con soporte PostgreSQL 17, Active Directory/LDAP,
SLAs parametrizables, CMDB/ERP Oracle y portal React estilo Linear.

%prep
# Source tree is packaged directly from repository

%install
mkdir -p %{buildroot}/opt/servicedelivery/{backend,frontend,scripts}
mkdir -p %{buildroot}/etc/servicedelivery/ssl
mkdir -p %{buildroot}/var/lib/servicedelivery/backups
mkdir -p %{buildroot}/var/log/servicedelivery
mkdir -p %{buildroot}%{_unitdir}
mkdir -p %{buildroot}/etc/nginx/conf.d
mkdir -p %{buildroot}/etc/cron.d
mkdir -p %{buildroot}/etc/sudoers.d

cp -r backend/* %{buildroot}/opt/servicedelivery/backend/
cp -r frontend/dist %{buildroot}/opt/servicedelivery/frontend/
cp -r deploy/rocky10/scripts/* %{buildroot}/opt/servicedelivery/scripts/
install -m 0644 deploy/rocky10/systemd/servicedelivery-api.service %{buildroot}%{_unitdir}/
install -m 0644 deploy/rocky10/systemd/servicedelivery-scheduler.service %{buildroot}%{_unitdir}/
install -m 0644 deploy/rocky10/systemd/servicedelivery-scheduler.timer %{buildroot}%{_unitdir}/
install -m 0644 deploy/rocky10/nginx/servicedelivery.conf %{buildroot}/etc/nginx/conf.d/
install -m 0644 deploy/rocky10/cron/servicedelivery-backup %{buildroot}/etc/cron.d/
install -m 0440 deploy/rocky10/sudoers/servicedelivery-admin %{buildroot}/etc/sudoers.d/

%pre
getent group servicedelivery >/dev/null || groupadd -r servicedelivery
getent passwd servicedelivery >/dev/null || useradd -r -g servicedelivery -d /opt/servicedelivery -s /sbin/nologin servicedelivery

%post
systemctl daemon-reload
systemctl enable --now servicedelivery-api.service servicedelivery-scheduler.timer nginx

%files
/opt/servicedelivery
%dir /etc/servicedelivery
%dir /etc/servicedelivery/ssl
%dir /var/lib/servicedelivery/backups
%dir /var/log/servicedelivery
%{_unitdir}/servicedelivery-api.service
%{_unitdir}/servicedelivery-scheduler.service
%{_unitdir}/servicedelivery-scheduler.timer
/etc/nginx/conf.d/servicedelivery.conf
/etc/cron.d/servicedelivery-backup
/etc/sudoers.d/servicedelivery-admin
