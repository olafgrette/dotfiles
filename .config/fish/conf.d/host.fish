# Match short names in personal-hosts and hosts/ even when DHCP supplies an FQDN.
# uname is coreutils (always present); hostname is not (inetutils, optional on Arch).
set -l _host (string split . (uname -n))[1]
set -l _host_conf ~/.config/fish/conf.d/hosts/$_host.fish
if test -f $_host_conf
    source $_host_conf
end
