"""Optional offline checks against the specific Forever ZIPs in docs/ADDON_COMPATIBILITY.md.

No installation or extraction. Only the reviewed source ranges below can run.
The simulated client has no Blizzard secure execution or taint propagation.
"""
from hashlib import sha256
import re
from zipfile import ZipFile

from lupa.lua51 import LuaRuntime
from layer_lab import BOOT, ROOT, dev_modules
from finder_scenarios import MOCK


FOLDER = ROOT / "probe-logs" / "addon-compat"
REVIEWED = {
    "DaylightUI/Core.lua": ("73a85098d2fe632f18157e59509375d958471157dbb24a04616691d48b96ad2a", [(1302, 1321)]),
    "DaylightUI/Lfg/Browse.lua": ("fa8b11e596d270b7419ed242a76091a7bae391b9ec1c7f5b0af7255b5b5c7bb1", [(73, 99)]),
    "HuntersFieldGuide/Map.lua": ("b940354d6632c2190dd53d78c002dbe00f9750484ee00ddf99cb3148c9dd584f",
                                  [(3, 11), (70, 70), (530, 658), (932, 937)]),
    "Podium/Help.lua": ("b82e49a0305eb279c80f835abace7d341f10e484a4a19e79386cf94757ac1f8f", [(42, 58)]),
    "social_diary/UI/Blizzard/GroupFinder.lua": ("547c2352886ae96d7fedf363eb3134c431957510b67053da41ec3b81eae9e895",
                                                [(749, 762)]),
    "totalRP3/Modules/Map/MapDataProvider.lua": ("786a4b5ca15c8df925018190ac82de1f9208a61768bb701948d8fc8906131e9a", None),
}


def read_modules():
    files = sorted(FOLDER.glob("*.zip"))
    if len(files) != 15:
        raise SystemExit(f"Expected the 15 test ZIPs under {FOLDER}. See docs/ADDON_COMPATIBILITY.md")
    modules, hits, count = {}, [], 0
    tokens = re.compile(r"""warbandpvp|totalwarcraft|wbp_(?:wb|wbt|ctl|pres|report|scout)1|["']/tw["']""", re.I)
    for file in files:
        with ZipFile(file) as archive:
            for info in archive.infolist():
                path = info.filename
                if not path.lower().endswith((".lua", ".xml", ".toc")):
                    continue
                if info.file_size > 7_000_000:
                    raise ValueError(f"Unexpected large file {path}")
                text = archive.read(info).decode("utf-8-sig", "replace")
                count += 1
                if tokens.search(text):
                    hits.append(path)
                if path not in REVIEWED:
                    continue
                digest, ranges = REVIEWED[path]
                if sha256(text.encode()).hexdigest() != digest or path in modules:
                    raise ValueError(f"Source changed or duplicate module {path}. Review before using.")
                lines = text.splitlines()
                modules[path] = "\n".join(l for a, b in ranges for l in lines[a-1:b]) if ranges else text
    if hits or set(modules) != set(REVIEWED):
        raise ValueError((hits, REVIEWED.keys() - modules.keys()))
    print(f"PASS | {len(files)} ZIPs, {count} Lua/XML/TOC files, no literal name, slash or prefix overlap")
    return modules


def run():
    modules = read_modules()
    lua = LuaRuntime(register_eval=False, register_builtins=False, unpack_returned_tuples=True,
                     max_memory=64 * 1024 * 1024)
    lua.execute(BOOT)
    for source in dev_modules():
        lua.execute('assert(loadstring(...))("WarbandPvP",A)', source)
    lua.execute('emitEvent("ADDON_LOADED","WarbandPvP"); emitEvent("PLAYER_LOGIN")')
    lua.execute(MOCK)
    lua.execute("""
    local function noop() end
    local hooks, events, notices, errors = {}, {}, {}, {}
    local map=WorldMapFrame
    local add,remove,acquire=map.AddDataProvider,map.RemoveAllPinsByTemplate,map.AcquirePin
    local other={}
    function map:AddDataProvider(p) p:OnAdded(self) end
    function map:RemoveAllPinsByTemplate(t)
        if t:find("^WarbandPvP") then return remove(self,t) end
        other[t]=0
    end
    function map:AcquirePin(t,...)
        if t:find("^WarbandPvP") then return acquire(self,t,...) end
        other[t]=(other[t] or 0)+1
    end
    InputUtil={IsGamepadUIEnabled=function() return true end}
    local handler=function(msg) errors[#errors+1]=msg end
    local data={Ask=function(api,...) C_LFGList[api](...) end}
    local e={
        tostring=tostring, type=type, ipairs=ipairs, pairs=pairs, pcall=pcall, unpack=unpack,
        string={sub=string.sub,format=string.format}, table={remove=table.remove},
        WorldMapFrame=map, CreateFromMixins=CreateFromMixins, MapCanvasDataProviderMixin=MapCanvasDataProviderMixin,
        InputUtil=InputUtil, FieldGuideDB={pinsHidden=true}, ADDON="Podium",
        geterrorhandler=function() return handler end, seterrorhandler=function(fn) handler=fn end,
        DUI={RegisterEvent=function(k,fn) events[k]=fn end, Print=function(s) notices[#notices+1]=s end},
        L=setmetatable({},{__index=function(_,s) return s end}), remember=noop,
        Browse={Restore=noop,PickCategory=function() return 118 end,cat=118,acts={1002},Render=noop},
        C_Timer={After=noop}, Data=function() return data end, ns={Filters={LanguageArg=noop}},
        GroupFinder={}, On=function() return true end, OnRow=noop, OnHover=noop,
        LFGBrowseSearchEntry_Update=noop, LFGBrowseSearchEntryTooltip_UpdateAndShow=noop,
        hooksecurefunc=function(k,fn) hooks[k]=fn end
    }
    e._G=e
    local trp,hunter={},{CreateMapButton=noop,Active=function() return false end,
                         waypoint={mapID=1,x=.5,y=.4,title="Camp"}}
    function checked(path,source)
        local fn=assert(loadstring(source,"@"..path))
        setfenv(fn,e)
        fn(path,path:find("^totalRP3") and trp or hunter)
    end
    function verify()
        hunter:SetupMap()
        assert(hunter:GamepadUI())
        hunter.MapProvider:RefreshAllData()
        trp.MapDataProvider:OnScan({{},{}}, "RoleplayTestTemplate")
        assert(A.Report())
        local pin=assert(map.pool[1])
        assert(pin.active and other.FieldGuideWorldPinTemplate==1 and other.RoleplayTestTemplate==2)
        trp.MapDataProvider:OnHide()
        hunter.MapProvider:RemoveAllData()
        assert(pin.active and other.FieldGuideWorldPinTemplate==0 and other.RoleplayTestTemplate==0)
        map:Hide()
        A.OpenMap(A.List()[1])
        assert(not map:IsShown())

        assert(e.GroupFinder.Hook() and hooks.LFGBrowseSearchEntry_Update and hooks.LFGBrowseSearchEntryTooltip_UpdateAndShow)
        DaylightUILfg={IsVisible=function() return true end}
        e.Browse.Search()
        assert(searches==1 and e.Browse.sent[1002])
        assert(not A.FinderSearch() and searches==1)
        DaylightUILfg=nil
        assert(A.FinderSearch() and searches==2)
        handler("WarbandPvP/Map.lua: sample")
        handler("Podium/Help.lua: sample")
        assert(#errors==2)
        A.LayerCommand("start compatibility")
        for _,addon in ipairs({"DaylightUI","WarbandPvP"}) do
            events.ADDON_ACTION_BLOCKED("ADDON_ACTION_BLOCKED",addon,"Example")
            emitEvent("ADDON_ACTION_BLOCKED",addon,"Example")
            assert(A.DiagnosticText(true):find("namedAddon="..addon,1,true))
        end
        A.LayerCommand("stop")
        assert(#notices==1 and notices[1]:find("DaylightUI"))
    end
    """)
    for name, chunk in modules.items():
        lua.globals().checked(name, chunk)
    lua.globals().verify()
    print("PASS | reviewed Lua from 5 addons: map pins, controller, Finder, hook registration, error forwarding")


if __name__ == "__main__":
    run()
