#include <windows.h>
#include <cstdio>
#include <vector>

struct Topology {
    std::vector<DISPLAYCONFIG_PATH_INFO> paths;
    std::vector<DISPLAYCONFIG_MODE_INFO> modes;
    LONG read() {
        UINT32 p=0,m=0;
        LONG err = GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS,&p,&m);
        if (err) return err;
        paths.resize(p); modes.resize(m);
        err=QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS,&p,paths.data(),&m,modes.data(),nullptr);
        if(!err){paths.resize(p);modes.resize(m);}
        return err;
    }
    LONG apply(UINT32 flags) {
        return SetDisplayConfig(static_cast<UINT32>(paths.size()),paths.data(),
            static_cast<UINT32>(modes.size()),modes.data(),SDC_USE_SUPPLIED_DISPLAY_CONFIG|flags);
    }
};
int main(){
    Topology original;
    if(original.read() || original.paths.size()!=2 || GetSystemMetrics(SM_CMONITORS)!=2) return 2;
    bool tabletExtended = false;
    for (DWORD i=0;;++i) {
        DISPLAY_DEVICEW adapter{};
        adapter.cb = sizeof(adapter);
        if (!EnumDisplayDevicesW(nullptr, i, &adapter, 0)) break;
        if ((adapter.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP) &&
            !(adapter.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE) &&
            wcscmp(adapter.DeviceString, L"ScreenBridge Display")==0) tabletExtended = true;
    }
    if (!tabletExtended) return 2;
    LONG check=original.apply(SDC_VALIDATE);
    if(check){printf("restore-validate %ld\n",check);return 3;}
    LONG valid=SetDisplayConfig(0,nullptr,0,nullptr,SDC_VALIDATE|SDC_TOPOLOGY_CLONE);
    printf("clone-validate %ld\n",valid);
    if(valid)return 4;
    LONG apply=SetDisplayConfig(0,nullptr,0,nullptr,SDC_APPLY|SDC_TOPOLOGY_CLONE);
    printf("clone-apply %ld\n",apply);
    if(apply)return 5;
    Topology clone;
    if(!clone.read())printf("clone-paths %zu desktops %d\n",clone.paths.size(),GetSystemMetrics(SM_CMONITORS));
    fflush(stdout);
    Sleep(25000);
    LONG restore=original.apply(SDC_APPLY|SDC_SAVE_TO_DATABASE);
    if(restore){printf("exact-restore error %ld\n",restore);restore=SetDisplayConfig(0,nullptr,0,nullptr,SDC_APPLY|SDC_TOPOLOGY_EXTEND);}
    printf("restore %ld desktops %d\n",restore,GetSystemMetrics(SM_CMONITORS));
    return restore!=ERROR_SUCCESS;
}

