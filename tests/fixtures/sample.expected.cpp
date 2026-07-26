#define _ARMA_

class CfgPatches
{
	class Base
	{
		scope = 2;
		weight = 1.5;
		model = "\Sample\model.p3d";
		items[] = {"itemA","itemB"};
	};
};
class ExternalBase;
class Derived: ExternalBase
{
	items[] += {"itemC"};
	extraProp = 42;
};
class ForwardDecl;
delete Removed;
