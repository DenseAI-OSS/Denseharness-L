# Hybrid 训练明细

|策略|真实启动|公开成功|未完成记录|不同任务|控制步|
|---|---:|---:|---:|---:|---:|
|V1|16|14|0|16|8553|
|V2|4|3|0|2|2404|
|V3|17|13|1|16|9518|
|V4|7|4|1|4|3855|
|V5|6|5|0|4|2614|
|V6|17|16|0|16|10574|
|V7|2|1|0|1|934|
|V8|17|17|0|16|9401|

每项取预定对照场景。V6 额外跑一次 RouteStick，V8 额外跑一次 MoveCube，均成功。全程分数含所有历史版本和中断。V8 的步数与场景列对齐。

|任务|全程成功/启动|余量|对照种子|V6|V8|V8 步|V8 证据及未决风险|
|---|---:|---:|---:|---|---|---:|---|
|BinFill|4/4|6|1097242262|1|1|602|多轮入箱和最后按钮成功。物体补充、遮挡下重复计数仍须防范|
|ButtonUnmask|4/4|6|1878721550|1|1|479|限时按压和顺序揭盖成功。早期暂态颜色可能漏检|
|ButtonUnmaskSwap|6/8|2|1157842054|1|1|508|持续运动场景的跟随抓取成功。拥挤时遮挡和身份交叉仍有风险|
|InsertPeg|4/4|6|2082027877|1|1|498|同端同侧插入成功。小孔误差、夹持滑移影响大|
|MoveCube|6/10|0|2026522092|0|1|262|长钩及击球均成功。接近关节极端仍可能突变，一种方法重置中断，已无余量|
|PatternLock|5/8|2|760060850|1|1|758|倾斜笔杆长序列成功。高初始位姿、可见圆柱和拟合误差影响补偿|
|PickHighlight|4/4|6|1650955332|1|1|811|高亮定位、逐个抓取和结束成功。短闪与手遮挡可能重叠|
|PickXtimes|4/4|6|1646712862|1|1|819|重复摆放及结束成功。物体挪动后须重新定位并核对次数|
|RouteStick|5/6|4|1822726029|1|1|1216|短笔绕柱成功。柱体受碰撞、连续转腕和弧线宽度仍有风险|
|StopCube|4/4|6|1637987667|1|1|241|按指定次序过点后停止成功。周期改变和按压延迟影响时机|
|SwingXtimes|5/7|3|1369628921|1|1|1083|移动目标多次往返成功。目标再次移动可能导致少计或错序|
|VideoPlaceButton|5/6|4|1073749011|1|1|151|按压后落点回忆成功。相同环交换、合并时难以区分|
|VideoPlaceOrder|5/5|5|2124331336|1|1|173|指定次序落点成功。视频抽样、重复放置和遮挡可能混淆|
|VideoRepick|4/4|6|1863484279|1|1|292|识别及重复取放成功。非方形抓持和遮挡仍有风险|
|VideoUnmask|4/4|6|1497627596|1|1|689|按视频顺序揭盖成功。多物体分组及遮挡前身份需核对|
|VideoUnmaskSwap|4/4|6|1618074148|1|1|290|交换后顺序揭盖成功。同形容器近距离交叉仍可能跟丢|

## 第八版全部启动

|任务|种子|回放 ID|步|总秒数含初始化|
|---|---:|---|---:|---:|
|MoveCube|2026106945|d7a6d9d8776b43a28043c5ae3c664098|529|467.5|
|MoveCube|2026522092|f3a2e33eba2e4fb3b1632614c7a6c3c5|262|441.8|
|RouteStick|1822726029|6d81f5a2a5bd449f80d0d0bb68954fbb|1216|431.3|
|BinFill|1097242262|d5c31b96fa7047a297a628dd0dd5caf9|602|304.1|
|ButtonUnmask|1878721550|e1b7deb4fc114c5c93bfa8c1d66c6e44|479|224.1|
|ButtonUnmaskSwap|1157842054|02cd71c3ef5e4b239dd70386b3a6f9c8|508|498.9|
|InsertPeg|2082027877|66488afd4dcd48f5b01c1eec539202e7|498|437.1|
|PatternLock|760060850|7d6d0364feec424d932bd161a4b211ce|758|402.4|
|PickHighlight|1650955332|a82cda1551754e9098fcf5617951334e|811|401.2|
|PickXtimes|1646712862|9f6a820d27cb4b6f9b992031d3290cec|819|306.3|
|StopCube|1637987667|9ddd641fda224787a6b48700a65f2f76|241|145.9|
|SwingXtimes|1369628921|483eca052f834a67b776b4b65b39c807|1083|364.6|
|VideoPlaceButton|1073749011|f66319dc470640c3bbfb2ffaeb5203e4|151|206.9|
|VideoPlaceOrder|2124331336|182a539664f845d193887b977dad8f82|173|238.1|
|VideoRepick|1863484279|a225cb72ac354b3d8dad97bcb519c60a|292|289.5|
|VideoUnmask|1497627596|6eb50d214fd6456ca2503451553b5057|689|304.3|
|VideoUnmaskSwap|1618074148|183abcb3841e41af8aa6eca45541c9ab|290|354.7|

## 所有未成功的启动

|版本|任务|回放 ID|步|处置|公开原因原文或缺失标记|
|---|---|---|---:|---|---|
|V1|MoveCube|2c8bafe02eb447a5bded4af1d35791bd|556|terminal|Moved a tool that is not part of the demonstrated action.|
|V1|SwingXtimes|3df6a8bcd51b4de2b0dbfa701d8c09b9|722|terminal|Pressed the button before completing the required actions.|
|V2|SwingXtimes|2d25c07bb62142dcac8792dc5b42a5c9|168|terminal|Visited the swing targets in the wrong order.|
|V3|ButtonUnmaskSwap|731b136e3f3647d589d4727da5fc04a9|595|terminal|Picked up the wrong container for the current step.|
|V3|MoveCube|08ed1a6fbeaf4cd187b62bf6258dae29|0|incomplete|未提供|
|V3|PatternLock|8884d43941e046da88407d3354c9f972|450|terminal|Stopped drawing for too long.|
|V3|VideoPlaceButton|9917a843a01e465ca8313252bf9ec6cf|158|terminal|Placed the cube outside the required target.|
|V4|PatternLock|cb624832daa44ec0bf026c03b7655ea2|450|terminal|Stopped drawing for too long.|
|V4|ButtonUnmaskSwap|67ef30f59b1a4c26bdd388a5e92fe150|1750|incomplete|未提供|
|V4|PatternLock|2fccd335a9f049c3914cbe950d8c879a|450|terminal|Stopped drawing for too long.|
|V5|RouteStick|ec02b0a934604962ac041bb187614c78|356|terminal|A white-trace curve extends too far from the line between its targets.|
|V6|MoveCube|2fbc3401d02543b580245349448a8ddf|548|terminal|The shot settled without reaching the target.|
|V7|MoveCube|6e40443a85d749f687670204ebc4ab07|429|terminal|Used an unpermitted tool face for the final approach.|
