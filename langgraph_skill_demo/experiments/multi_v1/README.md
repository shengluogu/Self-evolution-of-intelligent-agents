# ALFWorld 多技能验证

每类从 quality_v4 的成功轨迹提炼，使用另一场景配对。deepseek-flash，80 步，24 步历史和结构化记忆。固定组不调用检索模型，自动组只在开头检索。

四组固定注入按全部加入顺序平均边际收益，正值表示节省。存在失败则只评价成功贡献。单次观察不作稳定性推断。自动组单列，含检索开销。

## heat

skill-0001 · target object search and acquisition · Use when the target object is not at a known location and may be stored on surfaces or inside closed containers.
skill-0002 · heat and relocate target object · Use after acquiring the target object when the goal requires heating it and placing it in a destination container.

|组|注入|成功|步数|Token|
|---|---|---|---|---|
|none|[]|True|14|18225|
|A|['skill-0001']|True|10|12660|
|B|['skill-0002']|True|12|20933|
|AB|['skill-0001', 'skill-0002']|True|10|13198|
|auto|['skill-0001', 'skill-0002']|True|13|22660|

|技能|成功贡献|节省步数|节省 Token|
|---|---|---|---|
|skill-0001|0.0|3.0|6650.0|
|skill-0002|0.0|1.0|-1623.0|

## light

skill-0001 · locate_and_take_target_item · Use when the required object is not in inventory and must be found in the environment.
skill-0002 · find_and_activate_required_tool · Use when the task requires a specific tool or appliance that has not yet been located.

|组|注入|成功|步数|Token|
|---|---|---|---|---|
|none|[]|True|20|41066|
|A|['skill-0001']|True|15|23349|
|B|['skill-0002']|True|21|37930|
|AB|['skill-0001', 'skill-0002']|True|12|17360|
|auto|['skill-0001', 'skill-0002']|True|16|26183|

|技能|成功贡献|节省步数|节省 Token|
|---|---|---|---|
|skill-0001|0.0|7.0|19143.5|
|skill-0002|0.0|1.0|4562.5|

## two

skill-0001 · Source-object acquisition · Use when multiple required objects are available at one source location; go to the source and take one target object at a time, returning as needed for additional objects.
skill-0002 · Destination delivery and progress · Use when carrying a required object to a designated destination and more than one object must ultimately be placed there.

|组|注入|成功|步数|Token|
|---|---|---|---|---|
|none|[]|True|23|33960|
|A|['skill-0001']|True|25|40098|
|B|['skill-0002']|True|24|37653|
|AB|['skill-0001', 'skill-0002']|True|24|39080|
|auto|['skill-0001', 'skill-0002']|True|25|42232|

|技能|成功贡献|节省步数|节省 Token|
|---|---|---|---|
|skill-0001|0.0|-1.0|-3782.5|
|skill-0002|0.0|0.0|-1337.5|
