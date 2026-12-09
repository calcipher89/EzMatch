import nuke

toolbar = nuke.menu("Nodes")
menu = toolbar.addMenu("EzMatch")
menu.addCommand("EzMatch", "nuke.createNode('EzMatch')")
menu.addCommand("EzSunGlow", "nuke.createNode('EzSunGlow')")
menu.addCommand("EzDepthMatch", "nuke.createNode('EzDepthMatch')")
