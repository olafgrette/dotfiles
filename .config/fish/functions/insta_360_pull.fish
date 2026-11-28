function __insta_360_check_drive --argument-names drive
    # The caller opens the directory on descriptor 3 before checking its identity.
    set -l mount_id
    command awk '$1 == "mnt_id:" {print $2}' /proc/self/fdinfo/3 | read mount_id
    if test -z "$mount_id"
        printf 'Cannot read mount ID for %s\n' "$drive" >&2
        return 1
    end
    if not command findmnt --id "$mount_id" --mountpoint "$drive" --source gdrive: --types fuse.rclone >/dev/null
        printf 'Expected rclone mount gdrive: at %s. Use --destination DIR for a local copy.\n' "$drive" >&2
        return 1
    end
end

function insta_360_pull --description 'Copy Insta360 recordings and proxies into dated folders'
    argparse --max-args 0 h/help n/dry-run s/source= d/destination= -- $argv; or return 2
    if set -q _flag_help
        printf '%s\n' \
            'Usage: insta_360_pull [--dry-run] [--source MOUNT] [--destination DIR]' \
            'Copies VID .insv files and paired LRV .lrv files. Never deletes source files.' \
            'The default destination requires the gdrive: rclone mount at ~/gdrive.' \
            'Folders use YYYY-MM-DDTHH-MM from the camera filename (no timezone conversion).' \
            'Existing files with the same name and size are skipped (no content check).' \
            'Stop recording before running.'
        return 0
    end

    set -l source /run/media/olaf/6431-3832
    set -l drive ~/gdrive
    set -l default_destination (path resolve -- "$drive/insta360_raws"); or return 1
    set -l destination "$default_destination"
    set -q _flag_source; and set source $_flag_source
    if set -q _flag_destination
        set destination (path resolve -- "$_flag_destination"); or return 1
    end
    if test "$destination" = "$default_destination"
        if not test -d "$drive"
            printf 'Drive mount directory not found: %s\n' "$drive" >&2
            return 1
        end
        __insta_360_check_drive "$drive" 3<"$drive"; or return 1
    end
    printf 'Scanning camera: %s\n' "$source"
    if not test -d "$source/DCIM"
        printf 'Camera DCIM directory not found: %s\n' "$source/DCIM" >&2
        return 1
    end
    set -l files "$source"/DCIM/**/*.insv "$source"/DCIM/**/*.lrv
    if test (count $files) -eq 0
        echo 'No .insv or .lrv files found.' >&2
        return 1
    end

    set -l targets
    set -l recordings
    printf 'Checking recording pairs (%d files)...\n' (count $files)
    # Check all pairs before copying anything. Match the recording ID as well as time.
    for file in $files
        set -l name (path basename -- "$file")
        if not string match -rq '^(VID_[0-9]{8}_[0-9]{6}_[0-9]{2}_[0-9]+\.insv|LRV_[0-9]{8}_[0-9]{6}_01_[0-9]+\.lrv)$' -- "$name"
            printf 'Unrecognized camera filename: %s\n' "$file" >&2
            return 1
        end
        set -l directory (path dirname -- "$file")
        set -l key (string replace -r '^(VID|LRV)_([0-9]{8}_[0-9]{6})_[0-9]{2}_([0-9]+)\..*$' '$2_$3' -- "$name")
        if not contains -- "$directory/$key" $recordings
            set -a recordings "$directory/$key"
        end
        set -l video (string replace -r '^(.*)_([0-9]+)$' 'VID_$1_00_$2.insv' -- "$key")
        set -l proxy (string replace -r '^(.*)_([0-9]+)$' 'LRV_$1_01_$2.lrv' -- "$key")
        for partner in "$video" "$proxy"
            if not test -s "$directory/$partner"
                printf 'Missing or empty recording partner: %s\n' "$directory/$partner" >&2
                return 1
            end
        end
        set -l stamp (string replace -r '^(VID|LRV)_([0-9]{4})([0-9]{2})([0-9]{2})_([0-9]{2})([0-9]{2}).*$' '$2-$3-$4T$5-$6' -- "$name")
        set -l target "$stamp/$name"
        if contains -- "$target" $targets
            printf 'Multiple source files map to: %s\n' "$destination/$target" >&2
            return 1
        end
        set -a targets "$target"
    end

    printf 'Ready: %d recordings, %d files -> %s\n' (count $recordings) (count $files) "$destination"
    set -l options --times --size-only --partial-dir=.rsync-partial --no-whole-file --mkpath --human-readable --itemize-changes --info=progress2 --outbuf=L
    if set -q _flag_dry_run
        set -a options --dry-run
    end
    for index in (seq (count $files))
        printf '\n[%d/%d] %s\n' $index (count $files) (path basename -- "$files[$index]")
        if set -q _flag_dry_run
            echo 'Previewing changes (filename and size)...'
        else
            echo 'Checking filename and size, then copying if needed...'
        end
        set -l result
        if test "$destination" = "$default_destination"
            # Pin the directory before checking its mount ID. A lazy unmount
            # cannot redirect rsync through this descriptor to the local disk.
            begin
                __insta_360_check_drive "$drive"; or return 1
                command rsync $options -- "$files[$index]" "/proc/self/fd/3/insta360_raws/$targets[$index]"
                set result $status
            end 3<"$drive"
            if not set -q result[1]
                printf 'Cannot open Drive mount directory: %s\n' "$drive" >&2
                return 1
            end
        else
            command rsync $options -- "$files[$index]" "$destination/$targets[$index]"
            set result $status
        end
        if test $result -ne 0
            printf '\nFailed [%d/%d], rsync exit %d: %s\n' $index (count $files) $result "$files[$index]" >&2
            return $result
        end
        printf '\n[%d/%d] Finished.\n' $index (count $files)
    end
    if set -q _flag_dry_run
        echo 'Preview complete. No files copied.'
    else
        printf 'Complete: %d files checked/copied.\n' (count $files)
    end
end
