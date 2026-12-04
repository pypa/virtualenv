Keep cached wheels usable offline when several runs share app-data; before, one run could delete the embed update log
while another wrote it, overwrite the wheel another had just recorded, or hold back a wheel a manual upgrade had just
picked.
