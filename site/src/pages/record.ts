import "./common";
import { type LiveRecord, load } from "../data";
import { find, start } from "../dom";
import { render } from "./record-view";

void start(async () => {
  find("#record").append(...render(await load<LiveRecord>("record")));
});
